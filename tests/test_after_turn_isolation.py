"""after_turn never raises, and one failing check doesn't stop the others."""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import LLMResult
from app.infra.persistence.db import Base
from app.infra.persistence.models import Conversation  # noqa: F401 - register models
from app.infra.persistence.unit_of_work import SQLAlchemyUnitOfWork
from app.learning.application.flow_orchestrator import LearningFlowOrchestrator

OWNER = "test-user"
CID = "conv-1"

LENGTH = "session-length-extraction"
OBJECTIVE = "lesson-objective-complete"
KEEP_GOING = "closure-continue-extraction"
FRAMING = "framing-answer-check"


class PromptsNamedAfterTheirSlug:
    def get_prompt(self, slug):
        return {"slug": slug, "system_prompt": slug, "model": None}


class NoSections:
    def resolve(self, tag):
        return None


class LLM:
    """Answers each check from `verdicts`. An exception as verdict is raised."""

    def __init__(self, verdicts) -> None:
        self._verdicts = verdicts
        self.calls: list[str] = []

    def complete(self, instructions, messages, model=None):
        self.calls.append(instructions)
        verdict = self._verdicts[instructions]
        if isinstance(verdict, Exception):
            raise verdict
        return LLMResult(
            text=verdict, model="fake", ttfb_ms=0, total_ms=0, input_tokens=0, output_tokens=0
        )


class BrokenSessions:
    def get(self, conversation_id):
        raise RuntimeError("no storage")

    def save(self, session):
        raise RuntimeError("no storage")


@pytest.fixture
def uow_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    make_session = sessionmaker(bind=engine, autoflush=False)
    return lambda: SQLAlchemyUnitOfWork(make_session())


def _seed(uow_factory, *, prompt_slug="course-session-init", length=8, last_answer):
    with uow_factory() as uow:
        uow.repo.create_conversation_with_id(
            CID, user_id=OWNER, prompt_slug=prompt_slug, session_length_minutes=length
        )
        answers = ["one", "two", "three", last_answer] if length else [last_answer]
        for answer in answers:
            uow.repo.append_message(CID, "assistant", "question")
            uow.repo.append_message(CID, "user", answer)
        uow.commit()


def _stored(uow_factory):
    with uow_factory() as uow:
        return uow.repo.get_conversation(CID, OWNER)


def _after_turn(uow_factory, llm, **kwargs):
    LearningFlowOrchestrator(
        uow_factory, llm, PromptsNamedAfterTheirSlug(), NoSections(), OWNER, **kwargs
    ).after_turn(CID)


def test_a_failed_length_check_leaves_the_later_checks_running(uow_factory):
    _seed(uow_factory, last_answer="can we keep going for 10 minutes")
    llm = LLM({LENGTH: RuntimeError("timeout"), OBJECTIVE: "YES", KEEP_GOING: "YES"})

    _after_turn(uow_factory, llm)

    assert llm.calls == [LENGTH, OBJECTIVE, KEEP_GOING]
    assert _stored(uow_factory)["session_length_minutes"] == 18  # 8, then 10 by keeping going


def test_a_failed_objective_check_keeps_the_length_change(uow_factory):
    _seed(uow_factory, last_answer="let's do 9 minutes")
    llm = LLM({LENGTH: "9", OBJECTIVE: RuntimeError("timeout")})

    _after_turn(uow_factory, llm)

    assert llm.calls == [LENGTH, OBJECTIVE]
    assert _stored(uow_factory)["session_length_minutes"] == 9
    assert _stored(uow_factory)["objective_met"] is False


def test_a_failed_keep_going_check_leaves_the_session_in_closure(uow_factory):
    _seed(uow_factory, last_answer="let's keep going")
    llm = LLM({OBJECTIVE: "YES", KEEP_GOING: RuntimeError("timeout")})

    _after_turn(uow_factory, llm)

    assert llm.calls == [OBJECTIVE, KEEP_GOING]
    assert _stored(uow_factory)["objective_met"] is True
    assert _stored(uow_factory)["session_length_minutes"] == 8


def test_unavailable_session_storage_does_not_stop_the_framing_check(uow_factory):
    _seed(
        uow_factory, prompt_slug="user-profile-collection", length=None, last_answer="what skill?"
    )
    llm = LLM({FRAMING: "NO"})

    _after_turn(uow_factory, llm, sessions=BrokenSessions())

    assert llm.calls == [FRAMING]
    assert _stored(uow_factory)["framing_turns_required"] == 5


def test_an_unknown_conversation_is_ignored(uow_factory):
    llm = LLM({})
    _after_turn(uow_factory, llm)
    assert llm.calls == []
