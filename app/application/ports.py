"""Application ports: abstract interfaces for infra adapters."""

from collections.abc import Callable, Iterable
from datetime import datetime
from types import TracebackType
from typing import Optional, Protocol, TypedDict


class StorageConflict(Exception):
    """A save clashed with a row stored since the caller last looked, so nothing was saved.

    Repositories raise it without saying what clashed. The service looks again and lets the domain
    decide, so a lost race gets the same answer as a plain repeat.
    """


class SlotResolver(Protocol):
    """Port for resolving prompt template slot tags to content strings.

    Chat owns this interface. A higher layer (Learning) may provide an adapter
    that reads from its own tables. Chat ships a default FileSlotResolver so
    the engine works standalone without any higher layer bound.
    """

    def resolve(self, tag: str) -> Optional[str]:
        """Return the rendered content for the given tag, or None if not found."""
        ...


class LearningFlowPort(Protocol):
    """Port for Learning's turn logic.

    ConversationService (Chat) reaches learning concepts — lesson/setup
    phases, session-length capture, the objective guard — only through this
    seam, never by importing app.learning directly (ADR 0011). Chat ships
    NullLearningFlow below so the engine works standalone without any higher
    layer bound, mirroring SlotResolver above.
    """

    def resolve_effective_prompt(  # noqa: PLR0913  # #93
        self,
        flow_slug: Optional[str],
        conv_meta: Optional[dict],
        created_at: Optional[datetime],
        history: Optional[list[dict[str, str]]],
        pending_messages: Optional[list[dict[str, str]]],
        uow: Optional["UnitOfWork"] = None,
    ) -> Optional[str]:
        """Return the prompt slug that should drive this turn.

        Flows without phases (or an unrecognized flow_slug) return flow_slug
        unchanged.

        `uow`, when given, is the CALLER's already-open unit of work — any
        writes this needs to make (e.g. bumping framing_turns_required) must
        go through it rather than opening a fresh one, since a second nested
        transaction on the same connection can deadlock (observed against the
        in-memory test DB's single shared connection). The caller commits.
        """
        ...

    def initial_session_length_minutes(self, flow_slug: Optional[str]) -> Optional[int]:
        """Return minutes to seed on a new conversation of this flow, or None if not applicable."""
        ...

    def after_turn(self, conversation_id: str) -> None:
        """Do whatever the turn that just ended calls for, such as moving a Session to Closure.

        Call it once per turn, after the learner's message and the reply are both stored: it reads
        them back. Its effects show from the next turn on.

        - Returns nothing and never raises. A part that fails is logged and the rest still runs.
        - Safe on any conversation. It does nothing when nothing applies, so don't check first.
        - Which checks run, and in what order, is internal. Don't rely on it.
        - Makes blocking LLM calls: run it off the event loop, and don't make the learner wait.
        - Opens its own units of work: never call it from inside an open one.
        """
        ...


class NullLearningFlow:
    """Default LearningFlowPort: every conversation is treated as a flat, phase-less prompt.

    Lets ConversationService run as a standalone chat engine with no Learning
    bound — the counterpart to FileSlotResolver's role for SlotResolver.
    """

    def resolve_effective_prompt(  # noqa: PLR0913  # #93
        self,
        flow_slug: Optional[str],
        conv_meta: Optional[dict],
        created_at: Optional[datetime],
        history: Optional[list[dict[str, str]]],
        pending_messages: Optional[list[dict[str, str]]],
        uow: Optional["UnitOfWork"] = None,
    ) -> Optional[str]:
        return flow_slug

    def initial_session_length_minutes(self, flow_slug: Optional[str]) -> Optional[int]:
        return None

    def after_turn(self, conversation_id: str) -> None:
        return None


class Timings(TypedDict):
    """TTFB and total latency in ms."""

    ttfb_ms: int
    total_ms: int


class LLMResult(TypedDict):
    """Result of a single non-streaming LLM call."""

    text: str
    model: str
    ttfb_ms: int
    total_ms: int
    input_tokens: int
    output_tokens: int


class StreamEvent(TypedDict, total=False):
    """Event from a streaming LLM call."""

    # "delta" for incremental text, "final" for completion metadata, "error" for failures.
    type: str
    # Present when type == "delta".
    delta: str
    # Present when type == "final".
    text: str
    model: str
    ttfb_ms: int
    total_ms: int
    input_tokens: int
    output_tokens: int
    # Present when type == "error".
    error_type: str  # e.g., "rate_limit", "timeout", "api_error"
    error_message: str  # Human-readable error description


class LLMPort(Protocol):
    """Port for LLM calls (OpenAI Responses API)."""

    def complete(
        self,
        instructions: str,
        messages: list[dict[str, str]],
        model: Optional[str] = None,
    ) -> LLMResult:
        """Run non-streaming completion; return assistant text, model, timings.

        If model is provided it overrides the adapter's default model.
        """
        ...

    def stream(
        self,
        instructions: str,
        messages: list[dict[str, str]],
        model: Optional[str] = None,
    ) -> Iterable[StreamEvent]:
        """Run streaming completion; yield StreamEvent items.

        If model is provided it overrides the adapter's default model.
        """
        ...


class ConversationRepo(Protocol):
    """Port for conversation and run persistence."""

    def get_messages(self, conversation_id: str, user_id: str) -> list[dict[str, str]]:
        """Return messages ordered by id (role, content). Empty if not owned by user_id."""
        ...

    def append_message(self, conversation_id: str, role: str, content: str) -> int:
        """Append a message to the conversation and return its id."""
        ...

    def create_conversation(self, user_id: str = "default") -> str:
        """Create a new conversation with a generated ID; return its id."""
        ...

    def create_conversation_with_id(
        self,
        conversation_id: str,
        name: Optional[str] = None,
        user_id: str = "default",
        prompt_slug: Optional[str] = None,
        session_length_minutes: Optional[int] = None,
    ) -> None:
        """Create a new conversation with a specific ID.

        Optionally sets name, user_id, prompt_slug, and session length.
        """
        ...

    def record_run(  # noqa: PLR0913  # #93
        self,
        conversation_id: str,
        assistant_message_id: int,
        prompt_slug: str,
        model: str,
        ttfb_ms: int,
        total_ms: int,
        input_tokens: Optional[int] = None,
        output_tokens: Optional[int] = None,
        finish_reason: Optional[str] = None,
    ) -> None:
        """Persist run metadata describing how an assistant message was generated."""
        ...

    def list_conversations(self, user_id: str, page: int, page_size: int) -> tuple[list[dict], int]:
        """Return (rows, total) for user_id ordered by created_at DESC with pagination."""
        ...

    def get_messages_with_metadata(self, conversation_id: str, user_id: str) -> list[dict]:
        """Return [{id, role, content, created_at}] ordered by id ASC.

        Empty if not owned by user_id.
        """
        ...

    def rename_conversation(self, conversation_id: str, name: str, user_id: str) -> None:
        """Set the display name for a conversation owned by user_id (no-op otherwise)."""
        ...

    def count_conversations_named(self, base_name: str) -> int:
        """Count conversations whose name equals base_name or matches 'base_name (N)'."""
        ...

    def delete_conversation(self, conversation_id: str, user_id: str) -> None:
        """Delete a conversation and all its messages and runs.

        Only if owned by user_id; no-op otherwise.
        """
        ...

    def truncate_from(self, conversation_id: str, message_id: int, user_id: str) -> None:
        """Delete messages with id >= message_id and their associated runs.

        No-op if not owned by user_id.
        """
        ...

    def get_conversation(self, conversation_id: str, user_id: str) -> Optional[dict]:
        """Return {id, name, created_at, ended_at, prompt_slug, session_length_minutes,
        objective_met, framing_turns_required}, or None if not found or not owned by user_id."""
        ...

    def list_all_conversations(self, page: int, page_size: int) -> tuple[list[dict], int]:
        """Return (rows, total) across ALL users, ordered by created_at DESC with pagination.

        Each row additionally carries `user_id` (list_conversations does not) since
        there's no single implicit owner. Admin only.
        """
        ...

    def get_conversation_any_owner(self, conversation_id: str) -> Optional[dict]:
        """Return {id, name, created_at, ended_at, prompt_slug, session_length_minutes, user_id},
        or None if not found. No owner check — admin only.
        """
        ...

    def update_session_length(self, conversation_id: str, user_id: str, minutes: int) -> None:
        """Set the per-session length (minutes) for a conversation owned by user_id."""
        ...

    def set_objective_met(self, conversation_id: str, user_id: str) -> None:
        """Latch the objective-met flag for a conversation owned by user_id."""
        ...

    def clear_objective_met(self, conversation_id: str, user_id: str) -> None:
        """Un-latch the objective-met flag (learner asked to keep going past closure)."""
        ...

    def set_framing_turns_required(self, conversation_id: str, user_id: str, turns: int) -> None:
        """Set the setup flow's required framing-turn count for a conversation owned by user_id."""
        ...

    def get_conversation_created_at(self, conversation_id: str) -> Optional[datetime]:
        """Return the created_at timestamp of the conversation, or None if not found."""
        ...

    def end_conversation(self, conversation_id: str, user_id: str) -> None:
        """Set ended_at = now(UTC) for the given conversation.

        Only if owned by user_id; no-op otherwise.
        """
        ...

    def get_active_conversation(self, user_id: str) -> Optional[str]:
        """Return the id of the active (ended_at IS NULL) conversation for user_id, or None."""
        ...

    def get_session_spend_usd(
        self, conversation_id: str, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all runs on this conversation.

        Raises if any run's model has no price entry.
        """
        ...

    def get_user_daily_spend_usd(
        self, user_id: str, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all of user_id's runs today (UTC).

        Raises if any run's model has no price entry.
        """
        ...

    def get_platform_daily_spend_usd(
        self, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all runs today (UTC), across all users.

        Raises if any run's model has no price entry.
        """
        ...

    def get_user_ids_with_runs_today(self) -> list[str]:
        """Return distinct user_ids that have at least one run today (UTC)."""
        ...


class PromptRepo(Protocol):
    """Port for prompt persistence."""

    def get_prompt(self, slug: str) -> Optional[dict]:
        """Return prompt dict {slug, name, system_prompt, model} or None if not found."""
        ...

    def get_prompt_or_default(self, slug: Optional[str], default_slug: str) -> dict:
        """Return prompt for slug, falling back to default_slug. Raises ValueError if neither found.

        Returned dict includes {slug, name, system_prompt, model} where model may be None.
        """
        ...

    def list_prompts(self, include_disabled: bool = False) -> list[dict]:
        """Return prompts as [{slug, name, system_prompt, model, is_active}] ordered by slug.

        When include_disabled=False (default), only active prompts are returned.
        """
        ...

    def upsert(self, slug: str, name: str, system_prompt: str, model: Optional[str] = None) -> None:
        """Insert or update a prompt by slug. model is the preferred model slug (or None)."""
        ...

    def create(self, slug: str, name: str, system_prompt: str, model: Optional[str] = None) -> None:
        """Insert a new prompt. Raises ValueError if slug already exists."""
        ...

    def update(self, slug: str, name: str, system_prompt: str, model: Optional[str] = None) -> bool:
        """Update an existing prompt. Returns False if not found."""
        ...

    def set_active(self, slug: str, is_active: bool) -> bool:
        """Set is_active flag. Returns False if prompt not found."""
        ...

    def delete(self, slug: str) -> bool:
        """Hard-delete a prompt row. Returns False if not found."""
        ...

    def is_used_in_runs(self, slug: str) -> bool:
        """Return True if the slug appears in any run record."""
        ...


class UnitOfWork(Protocol):
    """
    Unit of Work pattern: manages transaction boundaries.

    The UoW owns the session lifecycle and controls commit/rollback.
    Repositories should only add/flush, never commit.

    Usage:
        with uow:
            uow.repo.create_conversation_with_id(cid)
            uow.repo.append_message(cid, "user", "Hello")
            # ... more operations ...
            uow.commit()  # Atomic commit of all operations
    """

    repo: ConversationRepo

    def commit(self) -> None:
        """Commit the current transaction."""
        ...

    def rollback(self) -> None:
        """Rollback the current transaction."""
        ...

    def __enter__(self) -> "UnitOfWork":
        """Enter context manager."""
        ...

    def __exit__(
        self,
        exc_type: Optional[type[BaseException]],
        exc_val: Optional[BaseException],
        exc_tb: Optional[TracebackType],
    ) -> None:
        """Exit context manager; rollback on exception."""
        ...
