"""SQLAlchemy ORM models for Learning's tables.

Learning has its own declarative Base, because a layer never imports a lower layer's infra (ADR
0011). All the Bases' tables share one database and engine; app/main.py creates them at startup.
"""

from __future__ import annotations

from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, String
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


class Base(DeclarativeBase):
    """Base class for Learning's ORM models."""


class LearnerRow(Base):
    __tablename__ = "learners"

    # The same id as their row in Identity's `users`, with no foreign key to it: layers share an
    # id, never a foreign key (ADR 0007).
    id: Mapped[str] = mapped_column(String, primary_key=True)
    default_tutor_engine: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class CourseRow(Base):
    __tablename__ = "courses"

    id: Mapped[str] = mapped_column(String, primary_key=True)
    tutor_engine: Mapped[str] = mapped_column(String, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)


class LearnerCourseRow(Base):
    """Which Learner follows which Course: one Course per Learner, one Learner per Course."""

    __tablename__ = "learner_courses"

    # SQLite doesn't enforce these keys here: OnboardingService checks that the Learner exists, and
    # a Course is saved together with its link.
    course_id: Mapped[str] = mapped_column(ForeignKey("courses.id"), primary_key=True)
    learner_id: Mapped[str] = mapped_column(ForeignKey("learners.id"), unique=True, nullable=False)
