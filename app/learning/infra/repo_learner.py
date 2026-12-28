"""SQLAlchemy implementation of LearnerRepository."""

from __future__ import annotations

from typing import Optional

from sqlalchemy import ColumnElement, select
from sqlalchemy.orm import Session

from app.infra.persistence.transaction import as_utc, transaction
from app.learning.domain.learner import Course, Learner, TutorEngine
from app.learning.infra.models import CourseRow, LearnerCourseRow, LearnerRow


class SQLAlchemyLearnerRepo:
    """Learners and their Courses in Learning's tables."""

    def __init__(self, session: Session) -> None:
        self._session = session

    def get(self, learner_id: str) -> Optional[Learner]:
        with transaction(self._session) as db:
            row = db.get(LearnerRow, learner_id)
            if row is None:
                return None
            return Learner(
                id=row.id,
                default_tutor_engine=TutorEngine(row.default_tutor_engine),
                created_at=as_utc(row.created_at),
                course=_find_course(db, LearnerCourseRow.learner_id == learner_id),
            )

    def course_by_id(self, course_id: str) -> Optional[Course]:
        with transaction(self._session) as db:
            return _find_course(db, CourseRow.id == course_id)

    def add(self, learner: Learner) -> None:
        with transaction(self._session) as db:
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
        with transaction(self._session) as db:
            db.add(
                CourseRow(
                    id=course.id,
                    tutor_engine=course.tutor_engine.value,
                    created_at=course.created_at,
                )
            )
            db.add(LearnerCourseRow(course_id=course.id, learner_id=course.learner_id))
            db.commit()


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
        created_at=as_utc(row.created_at),
    )
