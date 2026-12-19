"""SQLAlchemy implementation of UserRepo."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.ports import StorageConflict
from app.identity.domain.user import Consent, User
from app.identity.infra.models import ConsentRecord, ConsentRow, UserRow


class SQLAlchemyUserRepo:
    """Users and Consents in Identity's tables. The old consent records are only read."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, user_id: str) -> Optional[User]:
        with self._transaction() as db:
            row = db.get(UserRow, user_id)
            old = db.get(ConsentRecord, user_id)
            if row is not None:
                created_at = row.created_at
            elif old is not None:
                created_at = old.consented_at
            else:
                return None
            consents = db.scalars(
                select(ConsentRow)
                .where(ConsentRow.user_id == user_id)
                .order_by(ConsentRow.accepted_at)
            )
            return User(
                id=user_id,
                created_at=_as_utc(created_at),
                consents=tuple(_consent(consent) for consent in consents),
                unversioned_consent_at=_as_utc(old.consented_at) if old else None,
            )

    def consent_by_id(self, consent_id: str) -> Optional[Consent]:
        with self._transaction() as db:
            row = db.get(ConsentRow, consent_id)
            return _consent(row) if row else None

    def add(self, user: User) -> None:
        with self._transaction() as db:
            db.add(UserRow(id=user.id, created_at=user.created_at))
            db.commit()

    def add_consent(self, consent: Consent) -> None:
        with self._transaction() as db:
            db.add(
                ConsentRow(
                    id=consent.id,
                    user_id=consent.user_id,
                    consent_version=consent.version,
                    accepted_at=consent.accepted_at,
                )
            )
            db.commit()

    @contextmanager
    def _transaction(self) -> Iterator[Session]:
        """End the transaction whatever happens. Saves commit first.

        Reads must end theirs too: every transaction here holds SQLite's write lock (BEGIN
        IMMEDIATE, app/infra/persistence/db.py), and the session can live as long as the request.
        """
        try:
            yield self._session
        except IntegrityError as e:
            raise StorageConflict from e
        finally:
            self._session.rollback()


def _consent(row: ConsentRow) -> Consent:
    return Consent(
        id=row.id,
        user_id=row.user_id,
        version=row.consent_version,
        accepted_at=_as_utc(row.accepted_at),
    )


def _as_utc(stored: datetime) -> datetime:
    """SQLite drops the timezone of a stored datetime. Every one we store is UTC."""
    return stored.replace(tzinfo=timezone.utc)
