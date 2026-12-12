"""What happens after a turn, observed through the streaming route.

Once a reply has streamed and been stored, the Scripted Tutor runs up to four checks: a Session
Length change, the Module Objective, keep going past Closure and, during Setup, an unanswered
Framing question. These tests pin which checks run, in what order, and what they leave behind.
They use only the route, a fake LLM and the stored conversation, so they hold however the checks
are organised inside.
"""

import json

import pytest
from fastapi.testclient import TestClient

from app.api import routes as api_routes
from app.application.ports import LLMResult, StreamEvent
from app.infra.persistence import db
from app.infra.persistence.unit_of_work import SQLAlchemyUnitOfWork
from app.main import app as main_app
from app.settings import Settings
from tests.conftest import TEST_USER

CID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"

LENGTH = "length"
OBJECTIVE = "objective"
KEEP_GOING = "keep going"
FRAMING = "framing"
REPLY = "reply"

MODEL = "gpt-4.1"  # the spend caps need a model with a price

# A phrase found only in that check's prompt (prompts/*.md).
_CHECK_MARKERS = {
    LENGTH: "asking to change the length of THIS study session",
    OBJECTIVE: "whether the learner has met the objective",
    KEEP_GOING: "asking to KEEP LEARNING today",
    FRAMING: "actually answered the tutor's most recent question",
}


class ScriptedLLM:
    """Streams a fixed reply, answers each check from `verdicts`, and records the order of calls."""

    def __init__(self, **verdicts: str) -> None:
        self._verdicts = {name.replace("_", " "): text for name, text in verdicts.items()}
        self.calls: list[str] = []
        self.messages: dict[str, list[dict[str, str]]] = {}

    def stream(self, instructions, messages, model=None):
        self.calls.append(REPLY)
        yield StreamEvent(type="final", text="tutor reply", model=MODEL, ttfb_ms=0, total_ms=0)

    def complete(self, instructions, messages, model=None):
        check = next(name for name, marker in _CHECK_MARKERS.items() if marker in instructions)
        self.calls.append(check)
        self.messages[check] = messages
        return LLMResult(
            text=self._verdicts[check],
            model=MODEL,
            ttfb_ms=0,
            total_ms=0,
            input_tokens=0,
            output_tokens=0,
        )


@pytest.fixture
def start(tmp_path):
    """Return a function that starts the app with a given LLM."""
    for tag in ("course", "user", "progress"):
        (tmp_path / tag).mkdir()
        (tmp_path / tag / f"{TEST_USER}.md").write_text(f"# {tag}")

    def _settings():
        settings = Settings()
        settings.sections_dir = str(tmp_path)
        return settings

    def _start(llm):
        main_app.dependency_overrides[api_routes.get_llm] = lambda: llm
        main_app.dependency_overrides[api_routes.get_settings] = _settings
        return client

    with TestClient(main_app) as client:
        yield _start
    main_app.dependency_overrides.clear()


def _seed(*, prompt_slug: str, learner_turns: int, session_length_minutes=None) -> None:
    with db.SessionLocal() as session, SQLAlchemyUnitOfWork(session) as uow:
        uow.repo.create_conversation_with_id(
            CID,
            user_id=TEST_USER,
            prompt_slug=prompt_slug,
            session_length_minutes=session_length_minutes,
        )
        uow.repo.append_message(CID, "assistant", "opening")
        for i in range(learner_turns):
            uow.repo.append_message(CID, "user", f"answer {i}")
            uow.repo.append_message(CID, "assistant", f"question {i}")
        uow.commit()


def _stored() -> dict:
    with db.SessionLocal() as session, SQLAlchemyUnitOfWork(session) as uow:
        return uow.repo.get_conversation(CID, TEST_USER)


def _send(client, text: str) -> list[tuple[str, dict]]:
    """Stream one turn and return its SSE events as (name, data)."""
    response = client.post(
        f"/u/{TEST_USER}/conversations/{CID}/stream",
        json={"messages": [{"role": "user", "content": text}]},
    )
    assert response.status_code == 200
    events = []
    for block in response.text.strip().split("\n\n"):
        fields = dict(line.split(": ", 1) for line in block.splitlines())
        events.append((fields["event"], json.loads(fields["data"])))
    return events


def _prompt_used(events: list[tuple[str, dict]]) -> str:
    return next(data["prompt_slug"] for name, data in events if name == "meta")


def test_session_turn_checks_length_then_objective_then_keep_going(start):
    # 5 learner turns in all: too few for the objective check at 60 minutes, enough at 10.
    _seed(prompt_slug="course-session-init", learner_turns=4, session_length_minutes=60)
    llm = ScriptedLLM(length="10", objective="YES", keep_going="YES")
    client = start(llm)

    events = _send(client, "can we keep going for 10 minutes")

    assert llm.calls == [REPLY, LENGTH, OBJECTIVE, KEEP_GOING]
    assert events[-1] == (
        "done",
        {"conversation_id": CID, "assistant_message": "tutor reply"},
    )
    # The reply is stored before the first check runs.
    assert llm.messages[OBJECTIVE][-1] == {"role": "assistant", "content": "tutor reply"}
    # 60 -> 10 by the length check, then 10 more minutes by keeping going.
    assert _stored()["session_length_minutes"] == 20
    assert _stored()["objective_met"] is False


def test_objective_check_uses_the_length_changed_on_the_same_turn(start):
    # 5 learner turns are enough for the objective check at 8 minutes, too few at 60.
    _seed(prompt_slug="course-session-init", learner_turns=4, session_length_minutes=8)
    llm = ScriptedLLM(length="60", objective="YES")
    client = start(llm)

    _send(client, "I have 60 minutes")

    assert llm.calls == [REPLY, LENGTH]
    assert _stored()["session_length_minutes"] == 60
    assert _stored()["objective_met"] is False


def test_objective_met_moves_the_next_turn_to_closure(start):
    _seed(prompt_slug="course-session-init", learner_turns=4, session_length_minutes=8)
    llm = ScriptedLLM(objective="YES")
    client = start(llm)

    assert _prompt_used(_send(client, "because it loops")) == "course-session-core"
    assert llm.calls == [REPLY, OBJECTIVE]
    assert _stored()["objective_met"] is True
    assert _prompt_used(_send(client, "thanks")) == "course-session-closure"


def test_known_bug_69_closure_is_undone_on_the_turn_that_triggers_it(start):
    """Known bug #69, pinned as it is today, not as it should be.

    The learner never saw a Closure invitation, yet the turn that meets the Module Objective also
    counts as asking to keep going past it. So the next turn is Core instead of Closure.
    """
    _seed(prompt_slug="course-session-init", learner_turns=4, session_length_minutes=8)
    llm = ScriptedLLM(objective="YES", keep_going="YES")
    client = start(llm)

    _send(client, "actually it loops")

    assert llm.calls == [REPLY, OBJECTIVE, KEEP_GOING]
    assert _stored()["objective_met"] is False
    assert _stored()["session_length_minutes"] == 18
    assert _prompt_used(_send(client, "thanks")) == "course-session-core"


def test_setup_turn_runs_only_the_framing_check(start):
    _seed(prompt_slug="user-profile-collection", learner_turns=1)
    llm = ScriptedLLM(framing="NO")
    client = start(llm)

    # Would trigger the length and keep-going checks if this were a Session.
    _send(client, "can we keep going for 10 minutes?")

    assert llm.calls == [REPLY, FRAMING]
    assert _stored()["framing_turns_required"] == 5
    assert _stored()["session_length_minutes"] is None
