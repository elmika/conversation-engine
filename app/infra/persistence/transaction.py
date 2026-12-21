"""The repositories' shared plumbing: one transaction per call, and stored times read back as UTC.

Identity's and Learning's repositories use it too, the one piece of Chat's infra they may import
(ADR 0011). They already share Chat's engine and its BEGIN IMMEDIATE.
"""

from __future__ import annotations

from datetime import datetime, timezone
from types import TracebackType
from typing import Literal

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.ports import StorageConflict


# A class, not a @contextmanager function: mutmut skips decorated functions, and this is the
# path a lost race takes. It keeps a function's name, so callers read `with transaction(...)`.
class transaction:
    """End the transaction whatever happens. Saves commit first.

    Reads must end theirs too: every transaction here holds SQLite's write lock (BEGIN
    IMMEDIATE, app/infra/persistence/db.py), and the session can live as long as the request.
    A save that clashes with a stored row raises StorageConflict.
    """

    def __init__(self, session: Session) -> None:
        self._session = session

    def __enter__(self) -> Session:
        return self._session

    def __exit__(
        self,
        exc_type: type[BaseException] | None,
        exc: BaseException | None,
        tb: TracebackType | None,
    ) -> Literal[False]:
        try:
            if isinstance(exc, IntegrityError):
                raise StorageConflict from exc
        finally:
            self._session.rollback()
        return False


def as_utc(stored: datetime) -> datetime:
    """SQLite drops the timezone of a stored datetime. Every one we store is UTC."""
    return stored.replace(tzinfo=timezone.utc)
