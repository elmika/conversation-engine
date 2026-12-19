"""The onboarding API: creating a User, their Consents, their Learner and their Course, over HTTP.

Every test makes its own ids: these tables aren't cleared between tests.
"""

import json
from datetime import datetime
from unittest.mock import MagicMock
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.routes import get_llm, require_consent
from app.application.ports import LLMResult, StreamEvent
from app.identity.infra.models import ConsentRecord, ConsentRow, UserRow
from app.infra.persistence import db
from app.learning.infra.models import CourseRow, LearnerCourseRow, LearnerRow
from app.main import app

VERSION = "2026-09-17"
NEXT_VERSION = "2027-01-01"

# The v1 and v7 examples are from RFC 9562.
BAD_IDS = {
    "v1": "c232ab00-9414-11ec-b3c8-9f6bdeced846",
    "v7": "017f22e2-79b0-7cc3-98c4-dc0c0c07398f",
    "junk": "junk",
}


@pytest.fixture
def client():
    """A client with the real consent check, which conftest.py bypasses everywhere else."""
    app.dependency_overrides.pop(require_consent, None)
    with TestClient(app) as c:
        yield c


def new_id() -> str:
    return str(uuid4())


def new_user(client) -> str:
    user_id = new_id()
    assert client.post("/users", json={"id": user_id}).status_code == 201
    return user_id


def accept(client, user_id, consent_id=None, version=VERSION):
    body = {"id": consent_id or new_id(), "consent_version": version}
    return client.post(f"/u/{user_id}/consent", json=body)


def enrol(client, learner_id, **body):
    return client.post("/learners", json={"id": learner_id, **body})


def start_course(client, learner_id, course_id=None, **body):
    return client.post(
        f"/learners/{learner_id}/courses", json={"id": course_id or new_id(), **body}
    )


def new_learner(client, **body) -> str:
    """Someone who has done every step but the Course."""
    user_id = new_user(client)
    assert accept(client, user_id).status_code == 201
    assert enrol(client, user_id, **body).status_code == 201
    return user_id


def refusal(response) -> tuple[int, str]:
    """The status and code of a refusal, which always explains itself too."""
    detail = response.json()["detail"]
    assert detail["message"]
    return response.status_code, detail["code"]


def existing(response):
    return response.json()["detail"]["existing"]


def test_a_new_user_is_created(client):
    user_id = new_id()
    r = client.post("/users", json={"id": user_id})
    assert r.status_code == 201
    assert r.json().keys() == {"id", "created_at"}
    assert r.json()["id"] == user_id
    assert datetime.fromisoformat(r.json()["created_at"]).tzinfo is not None


def test_a_consent_is_recorded(client):
    user_id, consent_id = new_user(client), new_id()
    r = accept(client, user_id, consent_id)
    assert r.status_code == 201
    assert r.json().keys() == {"id", "consent_version", "accepted_at"}
    assert (r.json()["id"], r.json()["consent_version"]) == (consent_id, VERSION)
    assert datetime.fromisoformat(r.json()["accepted_at"]).tzinfo is not None


def test_second_consent_to_same_version_returns_the_first(client):
    user_id = new_user(client)
    first = accept(client, user_id).json()
    second = accept(client, user_id)
    assert refusal(second) == (409, "already_exists")
    assert existing(second) == first


def test_new_version_is_a_second_consent(client):
    user_id = new_user(client)
    first = accept(client, user_id).json()
    second = accept(client, user_id, version=NEXT_VERSION)
    assert second.status_code == 201
    assert second.json()["id"] != first["id"]
    # Both are kept: each version still answers with its own Consent.
    assert existing(accept(client, user_id)) == first
    assert existing(accept(client, user_id, version=NEXT_VERSION)) == second.json()


@pytest.mark.parametrize("bad_id", BAD_IDS.values(), ids=BAD_IDS.keys())
def test_id_that_is_not_uuid4_is_rejected(client, bad_id):
    assert refusal(client.post("/users", json={"id": bad_id})) == (422, "invalid_id")
    assert refusal(accept(client, new_user(client), bad_id)) == (422, "invalid_id")
    assert refusal(enrol(client, bad_id)) == (422, "invalid_id")
    assert refusal(start_course(client, new_learner(client), bad_id)) == (422, "invalid_id")


def test_existing_id_returns_409_with_entity(client):
    user_id = new_id()
    user = client.post("/users", json={"id": user_id}).json()
    again = client.post("/users", json={"id": user_id})
    assert refusal(again) == (409, "already_exists")
    assert existing(again) == user

    consent = accept(client, user_id).json()
    # Another version, so only the id can match.
    again = accept(client, user_id, consent["id"], NEXT_VERSION)
    assert refusal(again) == (409, "already_exists")
    assert existing(again) == consent

    learner = enrol(client, user_id).json()
    again = enrol(client, user_id)
    assert refusal(again) == (409, "already_exists")
    assert existing(again) == learner

    course = start_course(client, user_id).json()
    for course_id in (course["id"], new_id()):  # a Learner has one Course, whatever the id
        again = start_course(client, user_id, course_id)
        assert refusal(again) == (409, "already_exists")
        assert existing(again) == course


def test_id_owned_by_someone_else_leaks_nothing(client):
    ana, ben = new_user(client), new_user(client)
    anas = accept(client, ana).json()

    taken = accept(client, ben, anas["id"])
    assert refusal(taken) == (409, "already_exists")
    assert existing(taken) is None
    assert ana not in taken.text
    assert anas["accepted_at"] not in taken.text

    # A User's id is the person, so a repeat gets the User, but never their Consents.
    repeat = client.post("/users", json={"id": ana})
    assert existing(repeat).keys() == {"id", "created_at"}

    # A Learner shares their User's id, so only a Course's id can be someone else's.
    ana, ben = new_learner(client), new_learner(client)
    anas = start_course(client, ana, tutor_engine="agent").json()
    taken = start_course(client, ben, anas["id"])
    assert refusal(taken) == (409, "already_exists")
    assert existing(taken) is None
    for secret in (ana, anas["tutor_engine"], anas["created_at"]):
        assert secret not in taken.text


def test_a_consent_needs_a_user(client):
    assert refusal(accept(client, new_id())) == (404, "user_not_found")


def test_a_consent_names_its_version(client):
    assert accept(client, new_user(client), version="").status_code == 422


def start_conversation(client, user_id) -> int:
    body = {"messages": [{"role": "user", "content": "Hi"}]}
    return client.post(f"/u/{user_id}/conversations", json=body).status_code


def test_a_conversation_needs_a_consent(client):
    user_id = new_user(client)
    status = client.get(f"/u/{user_id}/consent").json()
    assert status == {"consented": False, "consented_at": None}
    assert start_conversation(client, user_id) == 403

    consent = accept(client, user_id).json()
    status = client.get(f"/u/{user_id}/consent").json()
    assert status == {"consented": True, "consented_at": consent["accepted_at"]}
    assert start_conversation(client, user_id) == 200


def test_onboarding_creates_user_consent_learner_course(client):
    user_id, course_id = new_user(client), new_id()
    assert accept(client, user_id).status_code == 201

    learner = enrol(client, user_id)
    assert learner.status_code == 201
    assert learner.json().keys() == {"id", "default_tutor_engine", "created_at"}
    assert learner.json()["id"] == user_id
    assert datetime.fromisoformat(learner.json()["created_at"]).tzinfo is not None

    course = start_course(client, user_id, course_id)
    assert course.status_code == 201
    assert course.json().keys() == {"id", "tutor_engine", "created_at"}
    assert course.json()["id"] == course_id
    assert datetime.fromisoformat(course.json()["created_at"]).tzinfo is not None


def test_learner_without_consent_is_403(client):
    no_user = new_id()
    for user_id in (new_user(client), no_user):
        assert refusal(enrol(client, user_id)) == (403, "consent_required")
        assert refusal(start_course(client, user_id)) == (404, "learner_not_found")


@pytest.fixture
def set_default_engine(client, monkeypatch):
    """Change the platform's default Tutor Engine, as DEFAULT_TUTOR_ENGINE does."""

    def _set(engine: str) -> None:
        monkeypatch.setattr(app.state.settings, "default_tutor_engine", engine)

    return _set


def test_course_engine_from_request(client):
    learner_id = new_learner(client, default_tutor_engine="scripted")
    assert start_course(client, learner_id, tutor_engine="agent").json()["tutor_engine"] == "agent"


def test_course_engine_from_learner_default(client):
    learner_id = new_learner(client, default_tutor_engine="agent")
    assert start_course(client, learner_id).json()["tutor_engine"] == "agent"


def test_repeat_with_other_engine_keeps_the_first(client):
    learner_id = new_learner(client, default_tutor_engine="agent")
    repeat = enrol(client, learner_id, default_tutor_engine="scripted")
    assert existing(repeat)["default_tutor_engine"] == "agent"

    course = start_course(client, learner_id, tutor_engine="agent").json()
    repeat = start_course(client, learner_id, course["id"], tutor_engine="scripted")
    assert existing(repeat) == course
    assert status(client, learner_id)["course"]["tutor_engine"] == "agent"


@pytest.mark.parametrize("setting", ["scripted", "agent"])
def test_missing_engine_stores_the_setting(client, set_default_engine, setting):
    set_default_engine(setting)
    user_id = new_user(client)
    accept(client, user_id)
    assert enrol(client, user_id).json()["default_tutor_engine"] == setting
    assert start_course(client, user_id).json()["tutor_engine"] == setting


def test_learner_keeps_engine_when_setting_changes(client, set_default_engine):
    set_default_engine("agent")
    learner_id = new_learner(client)
    set_default_engine("scripted")
    assert start_course(client, learner_id).json()["tutor_engine"] == "agent"


def test_an_unknown_engine_is_rejected(client):
    user_id = new_user(client)
    accept(client, user_id)
    assert enrol(client, user_id, default_tutor_engine="classic").status_code == 422
    enrol(client, user_id)
    assert start_course(client, user_id, tutor_engine="classic").status_code == 422


def status(client, user_id) -> dict:
    r = client.get(f"/u/{user_id}/status")
    assert r.status_code == 200
    return r.json()


def test_status_after_each_step(client):
    user_id, course_id = new_id(), new_id()

    def assert_missing(*steps):
        assert status(client, user_id) == {
            "has_profile": False,
            "onboarding": {"missing": list(steps), "awaiting_migration": False},
            "course": None,
        }

    assert_missing("user", "consent", "learner", "course")
    client.post("/users", json={"id": user_id})
    assert_missing("consent", "learner", "course")
    accept(client, user_id)
    assert_missing("learner", "course")
    enrol(client, user_id)
    assert_missing("course")
    start_course(client, user_id, course_id, tutor_engine="scripted")
    assert status(client, user_id) == {
        "has_profile": False,
        "onboarding": {"missing": [], "awaiting_migration": False},
        "course": {"id": course_id, "tutor_engine": "scripted", "tutor_available": True},
    }


@pytest.fixture
def llm(client):
    """A model that always answers, and records its calls."""
    usage = {"ttfb_ms": 1, "total_ms": 1, "input_tokens": 0, "output_tokens": 0}
    answer = {"model": "gpt-4.1", **usage}  # a real one: recording a turn looks up its price
    mock = MagicMock()
    mock.complete.return_value = LLMResult(text="YES", **answer)
    mock.stream.side_effect = lambda *_, **__: iter(
        [StreamEvent(type="final", text="Hello", **answer)]
    )
    app.dependency_overrides[get_llm] = lambda: mock
    yield mock
    app.dependency_overrides.pop(get_llm, None)


@pytest.fixture
def sections_dir(client, monkeypatch, tmp_path):
    """An empty folder for the learners' files."""
    monkeypatch.setattr(app.state.settings, "sections_dir", str(tmp_path))
    return tmp_path


MESSAGES = {"messages": [{"role": "user", "content": "Hi"}]}


@pytest.mark.parametrize(
    "path, body",
    [
        ("conversations", MESSAGES),
        ("conversations/stream", MESSAGES),
        ("conversations/init-stream", {}),
    ],
)
def test_agent_course_is_stored_but_cannot_start(client, llm, path, body):
    learner_id = new_learner(client)
    course = start_course(client, learner_id, tutor_engine="agent")
    assert course.status_code == 201
    assert status(client, learner_id)["course"] == {
        "id": course.json()["id"],
        "tutor_engine": "agent",
        "tutor_available": False,
    }

    refused = client.post(f"/u/{learner_id}/{path}", json=body)
    assert refusal(refused) == (501, "tutor_unavailable")
    assert llm.mock_calls == []
    assert client.get(f"/u/{learner_id}/conversations").json()["total"] == 0


def opening(client, user_id) -> dict:
    """Open a session as the app does, and return its `meta` event."""
    r = client.post(f"/u/{user_id}/conversations/init-stream", json={})
    assert r.status_code == 200
    events = {
        block.split("\n")[0].removeprefix("event: "): json.loads(block.split("data: ")[1])
        for block in r.text.strip().split("\n\n")
    }
    assert events["done"]["assistant_message"] == "Hello"
    return events["meta"]


def test_scripted_setup_runs_on_the_new_course(client, llm, sections_dir):
    learner_id = new_learner(client)
    course = start_course(client, learner_id, tutor_engine="scripted").json()

    meta = opening(client, learner_id)
    assert meta["prompt_slug"] == "user-profile-collection"
    conversation = f"/u/{learner_id}/conversations/{meta['conversation_id']}"
    for answer in ("Ana", "Baking", "Curiosity", "20 minutes"):
        body = {"messages": [{"role": "user", "content": answer}]}
        assert client.post(conversation, json=body).status_code == 200
    assert client.post(f"{conversation}/complete-setup").status_code == 200

    after = status(client, learner_id)
    assert after["has_profile"] is True
    assert after["course"]["id"] == course["id"]


class TestSomeoneWithOnlyAnOldConsentRecord:
    """They consented before consent screens had versions. Nothing is written for them."""

    @pytest.fixture
    def user_id(self, client):
        user_id = new_id()
        with db.SessionLocal() as session:
            session.add(ConsentRecord(user_id=user_id))
            session.commit()
        return user_id

    @pytest.fixture(autouse=True)
    def no_new_rows(self, user_id):
        before = count_rows()
        yield
        assert count_rows() == before

    def test_they_have_consented(self, client, user_id):
        status = client.get(f"/u/{user_id}/consent").json()
        assert status["consented"] is True
        assert status["consented_at"] is not None
        assert start_conversation(client, user_id) == 200

    def test_they_are_already_a_user(self, client, user_id):
        r = client.post("/users", json={"id": user_id})
        assert refusal(r) == (409, "already_exists")
        assert existing(r)["id"] == user_id

    def test_they_cannot_accept_a_version(self, client, user_id):
        assert refusal(accept(client, user_id)) == (409, "consent_predates_versioning")

    def test_awaiting_migration_creates_nothing(self, client, user_id):
        assert status(client, user_id) == {
            "has_profile": False,
            "onboarding": {"missing": [], "awaiting_migration": True},
            "course": None,
        }
        assert refusal(client.post("/users", json={"id": user_id})) == (409, "already_exists")
        assert refusal(accept(client, user_id)) == (409, "consent_predates_versioning")
        assert refusal(enrol(client, user_id)) == (409, "awaiting_migration")
        assert refusal(start_course(client, user_id)) == (404, "learner_not_found")

    def test_awaiting_migration_still_starts_a_scripted_session(
        self, client, llm, sections_dir, user_id
    ):
        for tag in ("user", "course", "progress"):
            (sections_dir / tag).mkdir()
            (sections_dir / tag / f"{user_id}.md").write_text("# Course: Baking")
        assert opening(client, user_id)["prompt_slug"] == "course-session-init"


TABLES = (UserRow, ConsentRow, ConsentRecord, LearnerRow, CourseRow, LearnerCourseRow)


def count_rows() -> dict:
    with db.SessionLocal() as session:
        return {
            model.__tablename__: session.scalar(select(func.count()).select_from(model))
            for model in TABLES
        }
