"""Loading and saving Sessions.

A Session is stored on its Conversation's record: there is no table of its own. This module is the
only place that knows which columns hold it.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Optional, Protocol

from app.application.ports import UnitOfWork
from app.learning.domain.session import Session


class SessionRepository(Protocol):
    """Where Sessions are kept."""

    def get(self, conversation_id: str) -> Optional[Session]:
        """Load the Session held in this Conversation, or None if it holds none.

        None for an unknown Conversation, someone else's, or one without a Session Length, such as
        Setup.
        """
        ...

    def save(self, session: Session) -> None:
        """Store what changed since `get`, all at once, and leave every other field alone."""
        ...


def session_from_record(record: Optional[dict], started_at: Optional[datetime]) -> Session:
    """Build a Session from a conversation record and its start time.

    For callers that already hold the record, inside an open UnitOfWork. Others use a repository.
    """
    record = record or {}
    if started_at is not None and started_at.tzinfo is None:
        started_at = started_at.replace(tzinfo=timezone.utc)  # SQLite drops the timezone
    return Session(
        id=record.get("id") or "",
        started_at=started_at,
        length_minutes=record.get("session_length_minutes"),
        objective_met=bool(record.get("objective_met")),
    )


class UnitOfWorkSessionRepository:
    """SessionRepository over the chat engine's UnitOfWork, for one learner.

    Each call is its own UnitOfWork, so never call it from inside an open one.
    """

    def __init__(self, uow_factory: Callable[[], UnitOfWork], user_id: str) -> None:
        self._uow_factory = uow_factory
        self._user_id = user_id

    def get(self, conversation_id: str) -> Optional[Session]:
        with self._uow_factory() as uow:
            record = uow.repo.get_conversation(conversation_id, self._user_id)
            if not record or record.get("session_length_minutes") is None:
                return None
            started_at = uow.repo.get_conversation_created_at(conversation_id)
        return session_from_record(record, started_at)

    def save(self, session: Session) -> None:
        changed = session.changed_fields
        if not changed:
            return
        with self._uow_factory() as uow:
            if "length_minutes" in changed and session.length_minutes is not None:
                uow.repo.update_session_length(session.id, self._user_id, session.length_minutes)
            if "objective_met" in changed:
                if session.objective_met:
                    uow.repo.set_objective_met(session.id, self._user_id)
                else:
                    uow.repo.clear_objective_met(session.id, self._user_id)
            uow.commit()
