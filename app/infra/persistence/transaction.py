"""The repositories' shared plumbing: one transaction per call, and stored times read back as UTC.

Identity's and Learning's repositories use it too, the one piece of Chat's infra they may import
(ADR 0011). They already share Chat's engine and its BEGIN IMMEDIATE.
"""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone

from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.ports import StorageConflict


@contextmanager
def transaction(session: Session) -> Iterator[Session]:
    """End the transaction whatever happens. Saves commit first.

    Reads must end theirs too: every transaction here holds SQLite's write lock (BEGIN
    IMMEDIATE, app/infra/persistence/db.py), and the session can live as long as the request.
    A save that clashes with a stored row raises StorageConflict.
    """
    try:
        yield session
    except IntegrityError as e:
        raise StorageConflict from e
    finally:
        session.rollback()


def as_utc(stored: datetime) -> datetime:
    """SQLite drops the timezone of a stored datetime. Every one we store is UTC."""
    return stored.replace(tzinfo=timezone.utc)
