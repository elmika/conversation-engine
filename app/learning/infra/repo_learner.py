"""SQLAlchemy implementation of LearnerRepository."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Optional

from sqlalchemy import ColumnElement, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.application.ports import StorageConflict
from app.learning.domain.learner import Course, Learner, TutorEngine
from app.learning.infra.models import CourseRow, LearnerCourseRow, LearnerRow


class SQLAlchemyLearnerRepo:
    """Learners and their Courses in Learning's tables."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, learner_id: str) -> Optional[Learner]:
        with self._transaction() as db:
            row = db.get(LearnerRow, learner_id)
            if row is None:
                return None
            return Learner(
                id=row.id,
                default_tutor_engine=TutorEngine(row.default_tutor_engine),
                created_at=_as_utc(row.created_at),
                course=_find_course(db, LearnerCourseRow.learner_id == learner_id),
            )

    def course_by_id(self, course_id: str) -> Optional[Course]:
        with self._transaction() as db:
            return _find_course(db, CourseRow.id == course_id)

    def add(self, learner: Learner) -> None:
        with self._transaction() as db:
            db.add(
                LearnerRow(
                    id=learner.id,
                    default_tutor_engine=learner.default_tutor_engine.value,
                    created_at=learner.created_at,
                )
            )
            db.commit()

    def add_course(self, course: Course) -> None:
        # One transaction for both rows, so a lost race leaves no Course without a Learner.
        with self._transaction() as db:
            db.add(
                CourseRow(
                    id=course.id,
                    tutor_engine=course.tutor_engine.value,
                    created_at=course.created_at,
                )
            )
            db.add(LearnerCourseRow(course_id=course.id, learner_id=course.learner_id))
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


def _find_course(db: Session, condition: ColumnElement[bool]) -> Optional[Course]:
    """The one Course matching `condition`, with the Learner its link names."""
    found = db.execute(
        select(CourseRow, LearnerCourseRow.learner_id)
        .join(LearnerCourseRow, LearnerCourseRow.course_id == CourseRow.id)
        .where(condition)
    ).one_or_none()
    if found is None:
        return None
    row, learner_id = found
    return Course(
        id=row.id,
        learner_id=learner_id,
        tutor_engine=TutorEngine(row.tutor_engine),
        created_at=_as_utc(row.created_at),
    )


def _as_utc(stored: datetime) -> datetime:
    """SQLite drops the timezone of a stored datetime. Every one we store is UTC."""
    return stored.replace(tzinfo=timezone.utc)
