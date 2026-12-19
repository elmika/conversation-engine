"""SQLAlchemy ORM models for Identity's tables.

Identity has its own declarative Base: a layer never imports a lower layer's infra (ADR 0011), and
Chat's Base lives in app/infra/. Both Bases' tables share one database and engine; app/main.py
creates each Base's tables at startup.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String, UniqueConstraint, func
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for Identity's ORM models."""


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ConsentRow(Base):
    """One User's acceptance of one version of the consent screen."""

    __tablename__ = "consents"
    __table_args__ = (UniqueConstraint("user_id", "consent_version"),)

    id: Mapped[str] = mapped_column(String, primary_key=True)
    # SQLite doesn't enforce this key here: IdentityService checks that the User exists.
    user_id: Mapped[str] = mapped_column(ForeignKey("users.id"), nullable=False)
    consent_version: Mapped[str] = mapped_column(String, nullable=False)
    accepted_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class ConsentRecord(Base):
    """A Consent from before consent screens had versions."""

    __tablename__ = "consent_records"

    # One row per person. Nothing writes here any more: a new Consent is a ConsentRow. Old records
    # are still read (SQLAlchemyUserRepo.get), because they still count as consent.
    user_id: Mapped[str] = mapped_column(String, primary_key=True)
    consented_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), nullable=False
    )
