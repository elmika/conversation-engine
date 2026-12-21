"""SQLAlchemy implementation of UserRepo."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.identity.domain.user import Consent, User
from app.identity.infra.models import ConsentRecord, ConsentRow, UserRow
from app.infra.persistence.transaction import as_utc, transaction


class SQLAlchemyUserRepo:
    """Users and Consents in Identity's tables. The old consent records are only read."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, user_id: str) -> Optional[User]:
        with transaction(self._session) as db:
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
                created_at=as_utc(created_at),
                consents=tuple(_consent(consent) for consent in consents),
                unversioned_consent_at=as_utc(old.consented_at) if old else None,
            )

    def consent_by_id(self, consent_id: str) -> Optional[Consent]:
        with transaction(self._session) as db:
            row = db.get(ConsentRow, consent_id)
            return _consent(row) if row else None

    def add(self, user: User) -> None:
        with transaction(self._session) as db:
            db.add(UserRow(id=user.id, created_at=user.created_at))
            db.commit()

    def add_consent(self, consent: Consent) -> None:
        with transaction(self._session) as db:
            db.add(
                ConsentRow(
                    id=consent.id,
                    user_id=consent.user_id,
                    consent_version=consent.version,
                    accepted_at=consent.accepted_at,
                )
            )
            db.commit()


def _consent(row: ConsentRow) -> Consent:
    return Consent(
        id=row.id,
        user_id=row.user_id,
        version=row.consent_version,
        accepted_at=as_utc(row.accepted_at),
    )
