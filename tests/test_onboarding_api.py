"""The onboarding API: creating a User and recording their Consents, over HTTP.

Every test makes its own ids: these tables aren't cleared between tests.
"""

from datetime import datetime
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import func, select

from app.api.routes import require_consent
from app.identity.infra.models import ConsentRecord, ConsentRow, UserRow
from app.infra.persistence import db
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


def count_rows() -> dict:
    with db.SessionLocal() as session:
        return {
            model.__tablename__: session.scalar(select(func.count()).select_from(model))
            for model in (UserRow, ConsentRow, ConsentRecord)
        }
