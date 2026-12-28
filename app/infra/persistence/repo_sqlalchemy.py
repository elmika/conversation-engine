"""SQLAlchemy implementation of the ConversationRepo port."""

from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Callable, Optional

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from app.application.ports import ConversationRepo
from app.infra.persistence.models import Conversation, Message, Run


class SQLAlchemyConversationRepo(ConversationRepo):
    """Conversation persistence using SQLAlchemy Session."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def create_conversation(self, user_id: str = "default") -> str:
        """Create a new conversation with a generated ID; return its id."""
        conv_id = str(uuid.uuid4())
        self.create_conversation_with_id(conv_id, user_id=user_id)
        return conv_id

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
        conv = Conversation(
            id=conversation_id,
            name=name,
            user_id=user_id,
            prompt_slug=prompt_slug,
            session_length_minutes=session_length_minutes,
        )
        self._session.add(conv)

    def get_messages(self, conversation_id: str, user_id: str) -> list[dict[str, str]]:
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Message.conversation_id == conversation_id)
            .where(Conversation.user_id == user_id)
            .order_by(Message.id.asc())
        )
        rows = self._session.execute(stmt).scalars().all()
        return [{"role": m.role, "content": m.content} for m in rows]

    def append_message(self, conversation_id: str, role: str, content: str) -> int:
        msg = Message(conversation_id=conversation_id, role=role, content=content)
        self._session.add(msg)
        self._session.flush()  # Flush to get the auto-generated ID
        return msg.id

    def list_conversations(self, user_id: str, page: int, page_size: int) -> tuple[list[dict], int]:
        """Return (rows, total) for user_id ordered by created_at DESC with pagination."""
        total = self._session.execute(
            select(func.count()).select_from(Conversation).where(Conversation.user_id == user_id)
        ).scalar_one()

        first_msg_sq = (
            select(Message.content)
            .where(Message.conversation_id == Conversation.id)
            .where(Message.role == "user")
            .order_by(Message.id.asc())
            .limit(1)
            .correlate(Conversation)
            .scalar_subquery()
        )
        last_activity_sq = (
            select(func.max(Message.created_at))
            .where(Message.conversation_id == Conversation.id)
            .correlate(Conversation)
            .scalar_subquery()
        )

        stmt = (
            select(
                Conversation,
                first_msg_sq.label("first_message"),
                last_activity_sq.label("last_activity"),
            )
            .where(Conversation.user_id == user_id)
            .order_by(Conversation.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = self._session.execute(stmt).all()
        return [
            {
                "id": r.Conversation.id,
                "name": r.Conversation.name,
                "created_at": r.Conversation.created_at.isoformat(),
                "last_activity": (r.last_activity or r.Conversation.created_at).isoformat(),
                "first_message": (r.first_message or "")[:120],
                "ended_at": r.Conversation.ended_at.isoformat()
                if r.Conversation.ended_at
                else None,
            }
            for r in rows
        ], total

    def rename_conversation(self, conversation_id: str, name: str, user_id: str) -> None:
        conv = self._session.get(Conversation, conversation_id)
        if conv and conv.user_id == user_id:
            conv.name = name

    def count_conversations_named(self, base_name: str) -> int:
        from sqlalchemy import func, or_

        return (
            self._session.scalar(
                select(func.count()).where(
                    or_(
                        Conversation.name == base_name,
                        Conversation.name.like(f"{base_name} (%)"),
                    )
                )
            )
            or 0
        )

    def delete_conversation(self, conversation_id: str, user_id: str) -> None:
        conv = self._session.get(Conversation, conversation_id)
        if conv and conv.user_id == user_id:
            self._session.delete(conv)

    def truncate_from(self, conversation_id: str, message_id: int, user_id: str) -> None:
        """Delete messages with id >= message_id and their associated runs."""
        # Scope to the owning user — silently no-op for a conversation the user does not own.
        conv = self._session.get(Conversation, conversation_id)
        if conv is None or conv.user_id != user_id:
            return
        # Delete runs referencing messages that will be deleted
        msg_ids_sq = (
            select(Message.id)
            .where(Message.conversation_id == conversation_id)
            .where(Message.id >= message_id)
        )
        self._session.execute(delete(Run).where(Run.assistant_message_id.in_(msg_ids_sq)))
        self._session.execute(
            delete(Message).where(
                Message.conversation_id == conversation_id,
                Message.id >= message_id,
            )
        )

    def get_messages_with_metadata(self, conversation_id: str, user_id: str) -> list[dict]:
        """Return [{id, role, content, created_at}] ordered by id ASC."""
        stmt = (
            select(Message)
            .join(Conversation, Message.conversation_id == Conversation.id)
            .where(Message.conversation_id == conversation_id)
            .where(Conversation.user_id == user_id)
            .order_by(Message.id.asc())
        )
        rows = self._session.execute(stmt).scalars().all()
        return [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "created_at": m.created_at.isoformat(),
            }
            for m in rows
        ]

    def get_conversation(self, conversation_id: str, user_id: str) -> Optional[dict]:
        """Return conversation metadata, or None if not found or not owned by user_id.

        Keys: id, name, created_at, ended_at, prompt_slug, session_length_minutes.
        """
        row = self._session.get(Conversation, conversation_id)
        if row is None or row.user_id != user_id:
            return None
        return {
            "id": row.id,
            "name": row.name,
            "created_at": row.created_at.isoformat(),
            "ended_at": row.ended_at.isoformat() if row.ended_at else None,
            "prompt_slug": row.prompt_slug,
            "session_length_minutes": row.session_length_minutes,
            "objective_met": bool(row.objective_met),
            "framing_turns_required": row.framing_turns_required,
        }

    def list_all_conversations(self, page: int, page_size: int) -> tuple[list[dict], int]:
        """Return (rows, total) across all users, ordered by created_at DESC with pagination."""
        total = self._session.execute(select(func.count()).select_from(Conversation)).scalar_one()

        first_msg_sq = (
            select(Message.content)
            .where(Message.conversation_id == Conversation.id)
            .where(Message.role == "user")
            .order_by(Message.id.asc())
            .limit(1)
            .correlate(Conversation)
            .scalar_subquery()
        )
        last_activity_sq = (
            select(func.max(Message.created_at))
            .where(Message.conversation_id == Conversation.id)
            .correlate(Conversation)
            .scalar_subquery()
        )

        stmt = (
            select(
                Conversation,
                first_msg_sq.label("first_message"),
                last_activity_sq.label("last_activity"),
            )
            .order_by(Conversation.created_at.desc())
            .offset((page - 1) * page_size)
            .limit(page_size)
        )
        rows = self._session.execute(stmt).all()
        return [
            {
                "id": r.Conversation.id,
                "user_id": r.Conversation.user_id,
                "name": r.Conversation.name,
                "created_at": r.Conversation.created_at.isoformat(),
                "last_activity": (r.last_activity or r.Conversation.created_at).isoformat(),
                "first_message": (r.first_message or "")[:120],
                "ended_at": r.Conversation.ended_at.isoformat()
                if r.Conversation.ended_at
                else None,
            }
            for r in rows
        ], total

    def get_conversation_any_owner(self, conversation_id: str) -> Optional[dict]:
        """Return conversation metadata (including user_id) with no owner check. Admin only."""
        row = self._session.get(Conversation, conversation_id)
        if row is None:
            return None
        return {
            "id": row.id,
            "user_id": row.user_id,
            "name": row.name,
            "created_at": row.created_at.isoformat(),
            "ended_at": row.ended_at.isoformat() if row.ended_at else None,
            "prompt_slug": row.prompt_slug,
            "session_length_minutes": row.session_length_minutes,
        }

    def update_session_length(self, conversation_id: str, user_id: str, minutes: int) -> None:
        """Set the per-session length (minutes) for a conversation owned by user_id."""
        row = self._session.get(Conversation, conversation_id)
        if row and row.user_id == user_id:
            row.session_length_minutes = minutes

    def set_objective_met(self, conversation_id: str, user_id: str) -> None:
        """Latch the objective-met flag for a conversation owned by user_id."""
        row = self._session.get(Conversation, conversation_id)
        if row and row.user_id == user_id:
            row.objective_met = True

    def clear_objective_met(self, conversation_id: str, user_id: str) -> None:
        """Un-latch the objective-met flag (learner asked to keep going past closure)."""
        row = self._session.get(Conversation, conversation_id)
        if row and row.user_id == user_id:
            row.objective_met = False

    def set_framing_turns_required(self, conversation_id: str, user_id: str, turns: int) -> None:
        """Set the setup flow's required framing-turn count for a conversation owned by user_id."""
        row = self._session.get(Conversation, conversation_id)
        if row and row.user_id == user_id:
            row.framing_turns_required = turns

    def get_conversation_created_at(self, conversation_id: str) -> Optional[datetime]:
        """Return the created_at timestamp of the conversation, or None if not found."""
        row = self._session.get(Conversation, conversation_id)
        return row.created_at if row else None

    def end_conversation(self, conversation_id: str, user_id: str) -> None:
        """Set ended_at to the current UTC time for the given conversation (owned by user_id)."""
        row = self._session.get(Conversation, conversation_id)
        if row and row.user_id == user_id:
            row.ended_at = datetime.now(timezone.utc)

    def get_active_conversation(self, user_id: str) -> Optional[str]:
        """Return the id of the active (ended_at IS NULL) conversation for user_id, or None."""
        stmt = (
            select(Conversation.id)
            .where(Conversation.ended_at.is_(None))
            .where(Conversation.user_id == user_id)
            .limit(1)
        )
        return self._session.execute(stmt).scalar_one_or_none()

    @staticmethod
    def _sum_spend(
        rows: list[tuple[str, int, int]], price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Apply price_fn to each (model, input_tokens, output_tokens) row and sum.

        Fails closed: a row whose model has no price entry (price_fn returns None)
        raises rather than being silently skipped or treated as free.
        """
        total = 0.0
        for model, input_tokens, output_tokens in rows:
            cost = price_fn(model, input_tokens or 0, output_tokens or 0)
            if cost is None:
                raise ValueError(f"No price entry for model '{model}' — cannot compute spend")
            total += cost
        return total

    def get_session_spend_usd(
        self, conversation_id: str, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all runs on this conversation."""
        stmt = select(Run.model, Run.input_tokens, Run.output_tokens).where(
            Run.conversation_id == conversation_id
        )
        rows = self._session.execute(stmt).all()
        return self._sum_spend([tuple(r) for r in rows], price_fn)

    def get_user_daily_spend_usd(
        self, user_id: str, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all of user_id's runs today (UTC)."""
        midnight_utc = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(Run.model, Run.input_tokens, Run.output_tokens)
            .join(Conversation, Run.conversation_id == Conversation.id)
            .where(Conversation.user_id == user_id)
            .where(Run.created_at >= midnight_utc)
        )
        rows = self._session.execute(stmt).all()
        return self._sum_spend([tuple(r) for r in rows], price_fn)

    def get_user_ids_with_runs_today(self) -> list[str]:
        """Return distinct user_ids that have at least one run today (UTC)."""
        midnight_utc = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = (
            select(Conversation.user_id)
            .join(Run, Run.conversation_id == Conversation.id)
            .where(Run.created_at >= midnight_utc)
            .distinct()
        )
        return list(self._session.execute(stmt).scalars().all())

    def get_platform_daily_spend_usd(
        self, price_fn: Callable[[str, int, int], Optional[float]]
    ) -> float:
        """Sum estimated $ cost of all runs today (UTC), across all users."""
        midnight_utc = datetime.now(timezone.utc).replace(hour=0, minute=0, second=0, microsecond=0)
        stmt = select(Run.model, Run.input_tokens, Run.output_tokens).where(
            Run.created_at >= midnight_utc
        )
        rows = self._session.execute(stmt).all()
        return self._sum_spend([tuple(r) for r in rows], price_fn)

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
        run = Run(
            conversation_id=conversation_id,
            assistant_message_id=assistant_message_id,
            prompt_slug=prompt_slug,
            model=model,
            ttfb_ms=ttfb_ms,
            total_ms=total_ms,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            finish_reason=finish_reason,
        )
        self._session.add(run)
        # No commit - UnitOfWork handles transaction boundaries
