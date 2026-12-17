"""Chat stays standalone: it boots with only its own defaults and holds a conversation.

ADR 0011: every place a higher layer hooks into Chat goes through a port in Chat's application
ring with a simple default in Chat (NullLearningFlow, FileSlotResolver), and a test boots Chat with
only those defaults. routes.py always wires the real LearningFlowOrchestrator, so this file is
where the claim is shown. It constructs ConversationService directly and asserts flat, phase-less
behaviour: no prompt switching, no session-length seeding, and no LLM calls from the background
hooks. Nothing here imports app.learning or app.identity. In-memory repo + fakes, no network.
"""

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import LLMResult, NullLearningFlow, StreamEvent
from app.application.services import ConversationService
from app.domain.pricing import estimate_cost_usd
from app.infra.persistence.db import Base
from app.infra.persistence.models import Conversation, Message, Run  # noqa: F401 - register models
from app.infra.persistence.unit_of_work import SQLAlchemyUnitOfWork
from app.infra.slot_resolver_files import FileSlotResolver

TEST_USER = "test-user"
CID = "3fa85f64-5717-4562-b3fc-2c963f66afa6"  # valid UUID (append_and_stream validates format)

_PROMPTS = {
    "default": {
        "slug": "default",
        "system_prompt": "DEFAULT PROMPT",
        "model": None,
        "name": "default",
    },
}


class FakePromptRepo:
    def get_prompt(self, slug):
        return _PROMPTS.get(slug)

    def get_prompt_or_default(self, slug, default):
        return _PROMPTS.get(slug) or _PROMPTS.get(default)


class FakeLLM:
    def __init__(self) -> None:
        self.complete_calls: list = []

    def stream(self, instructions, messages, model=None):
        yield StreamEvent(type="final", text="ok", model=model or "fake", ttfb_ms=0, total_ms=0)

    def complete(self, instructions, messages, model=None) -> LLMResult:
        self.complete_calls.append((instructions, messages, model))
        return LLMResult(
            text="YES",
            model=model or "fake",
            ttfb_ms=0,
            total_ms=0,
            input_tokens=0,
            output_tokens=0,
        )


class _NullResolver:
    def resolve(self, tag):
        return None


@pytest.fixture
def uow_factory():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool, future=True
    )
    Base.metadata.create_all(engine)
    SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False)
    return lambda: SQLAlchemyUnitOfWork(SessionLocal())


def _service(uow_factory, llm) -> ConversationService:
    return ConversationService(
        uow_factory=uow_factory,
        llm=llm,
        prompt_repo=FakePromptRepo(),
        default_prompt_slug="default",
        default_model="gpt-4.1",
        slot_resolver=_NullResolver(),
        flow=NullLearningFlow(),
        user_id=TEST_USER,
    )


def test_create_and_stream_init_seeds_no_session_length(uow_factory):
    llm = FakeLLM()
    svc = _service(uow_factory, llm)
    conversation_id, events, used_slug, _, uow = svc.create_and_stream_init(prompt_slug="default")
    list(events)  # drain the stream
    with uow:
        conv = uow.repo.get_conversation(conversation_id, TEST_USER)
    assert used_slug == "default"
    assert conv["session_length_minutes"] is None


def test_append_and_stream_keeps_prompt_slug_unchanged(uow_factory):
    llm = FakeLLM()
    svc = _service(uow_factory, llm)
    with uow_factory() as uow:
        uow.repo.create_conversation_with_id(
            CID, user_id=TEST_USER, prompt_slug="default", session_length_minutes=None
        )
        uow.repo.append_message(CID, "assistant", "opening message")
        uow.commit()

    _, events, used_slug, _, _ = svc.append_and_stream(
        CID, [{"role": "user", "content": "let's do 30 minutes"}]
    )
    list(events)  # drain the stream

    assert used_slug == "default"  # no phase/closure branching for a flat prompt


def test_background_hooks_never_call_the_llm(uow_factory):
    llm = FakeLLM()
    svc = _service(uow_factory, llm)
    with uow_factory() as uow:
        uow.repo.create_conversation_with_id(
            CID, user_id=TEST_USER, prompt_slug="default", session_length_minutes=None
        )
        uow.repo.append_message(CID, "assistant", "opening")
        uow.repo.append_message(CID, "user", "I've got 45 minutes today")
        uow.commit()

    svc.after_turn(CID)

    assert (
        llm.complete_calls == []
    )  # NullLearningFlow's hooks are no-ops, unlike the real orchestrator


class EchoLLM:
    """Replies with a numbered echo of the last message, and keeps what it was asked."""

    def __init__(self) -> None:
        self.calls: list = []

    def stream(self, instructions, messages, model=None):
        raise AssertionError("this conversation is non-streaming")

    def complete(self, instructions, messages, model=None) -> LLMResult:
        self.calls.append((instructions, messages))
        reply = f"reply {len(self.calls)} to: {messages[-1]['content']}"
        return LLMResult(
            text=reply,
            model=model or "fake",
            ttfb_ms=0,
            total_ms=0,
            input_tokens=1,
            output_tokens=1,
        )


def test_chat_boots_with_only_its_own_defaults_and_holds_a_conversation(uow_factory, tmp_path):
    """Chat's own pieces only: NullLearningFlow, FileSlotResolver, its UnitOfWork, a fake LLM."""
    (tmp_path / "user").mkdir()
    (tmp_path / "user" / f"{TEST_USER}.md").write_text("Name: Ada", encoding="utf-8")
    _PROMPTS["with-user"] = {
        "slug": "with-user",
        "system_prompt": "You are talking to:\n{{user}}",
        "model": None,
        "name": "with-user",
    }
    llm = EchoLLM()
    svc = ConversationService(
        uow_factory=uow_factory,
        llm=llm,
        prompt_repo=FakePromptRepo(),
        default_prompt_slug="default",
        default_model="gpt-4.1",
        slot_resolver=FileSlotResolver(str(tmp_path), user_id=TEST_USER),
        flow=NullLearningFlow(),
        user_id=TEST_USER,
        # Chat's own price table, as routes.py passes it: the constructor's default prices
        # nothing, so the spend ceilings fail closed from the second turn on.
        price_fn=estimate_cost_usd,
    )
    try:
        conversation_id, first, _, _, _ = svc.create_and_chat(
            [{"role": "user", "content": "hello"}], prompt_slug="with-user"
        )
        _, second, _, _, _ = svc.append_and_chat(
            conversation_id, [{"role": "user", "content": "and again"}]
        )
    finally:
        del _PROMPTS["with-user"]

    assert first == "reply 1 to: hello"
    assert second == "reply 2 to: and again"
    # The {{user}} section came through Chat's FileSlotResolver, on both turns.
    assert all(instructions == "You are talking to:\nName: Ada" for instructions, _ in llm.calls)
    # The second call saw the whole conversation so far.
    assert [m["content"] for m in llm.calls[1][1]] == ["hello", first, "and again"]
    assert [(m["role"], m["content"]) for m in svc.get_active_messages(conversation_id)] == [
        ("user", "hello"),
        ("assistant", first),
        ("user", "and again"),
        ("assistant", second),
    ]
