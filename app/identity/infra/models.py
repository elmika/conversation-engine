"""SQLAlchemy ORM models for Identity's tables.

Identity has its own declarative Base: a layer never imports a lower layer's infra (ADR 0011), and
Chat's Base lives in app/infra/. Both Bases' tables share one database and engine; app/main.py
creates each Base's tables at startup.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, String, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for Identity's ORM models."""


class ConsentRecord(Base):
    __tablename__ = "consent_records"

    # One row per learner — consent is a single yes/no fact, not a log of
    # attempts. Recording is idempotent (see SQLAlchemyConsentRepo.record).
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    consented_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
