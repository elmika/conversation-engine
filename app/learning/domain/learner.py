"""The Learner aggregate: a person taking a Course, and every rule about creating either.

A refusal carries the entity that is already there, so the caller can answer with it (ADR 0008). The
current time is always passed in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

from app.domain.entity_id import IdTaken, entity_id
from app.identity.domain.user import ConsentStanding


class TutorEngine(str, Enum):
    """How a Course's Tutor is driven."""

    SCRIPTED = "scripted"
    AGENT = "agent"


@dataclass(frozen=True)
class Course:
    """The one Course a Learner follows. Its Tutor Engine never changes."""

    id: str
    learner_id: str
    tutor_engine: TutorEngine
    created_at: datetime


class ConsentRequired(Exception):
    """This person hasn't consented, so they can't become a Learner."""


class AwaitingMigration(Exception):
    """This person started before Learners existed. The migration creates theirs."""


class LearnerExists(Exception):
    """This id already has a Learner."""

    def __init__(self, learner: Learner) -> None:
        super().__init__("This Learner already exists")
        self.learner = learner


class CourseExists(Exception):
    """This Learner already has a Course."""

    def __init__(self, course: Course) -> None:
        super().__init__("This Course already exists")
        self.course = course


@dataclass(frozen=True)
class Learner:
    """A person taking a Course. They share their id with their User (ADR 0007)."""

    id: str
    default_tutor_engine: TutorEngine
    created_at: datetime
    course: Optional[Course] = None

    def start_course(
        self,
        course_id: str,
        engine: Optional[TutorEngine],
        at: datetime,
        id_holder: Optional[Course],
    ) -> Course:
        """Start this Learner's one Course, and return it to store.

        Without an `engine` it gets the Learner's default. `id_holder` is the Course that already
        has `course_id`, whoever follows it. Raises InvalidEntityId, IdTaken if that is another
        Learner's, and CourseExists if this Learner already has a Course.
        """
        course_id = entity_id(course_id)
        if id_holder is not None and id_holder.learner_id != self.id:
            raise IdTaken
        if self.course is not None:
            raise CourseExists(self.course)
        return Course(
            id=course_id,
            learner_id=self.id,
            tutor_engine=choose_engine(engine, self.default_tutor_engine),
            created_at=at,
        )


def tutor_is_available(course: Optional[Course]) -> bool:
    """Whether Setup can start. The Agent Tutor doesn't exist yet, so an Agent Course has to wait.

    Someone with no Course can start: they are from before Courses were stored.
    """
    return course is None or course.tutor_engine is TutorEngine.SCRIPTED


def is_awaiting_migration(standing: ConsentStanding, learner: Optional[Learner]) -> bool:
    """Whether this person started before consent versions and Learners existed."""
    return standing is ConsentStanding.UNVERSIONED and learner is None


def choose_engine(requested: Optional[TutorEngine], default: TutorEngine) -> TutorEngine:
    """The Tutor Engine asked for, else the default."""
    return requested or default


def enrol_learner(
    learner_id: str,
    standing: ConsentStanding,
    existing: Optional[Learner],
    engine: TutorEngine,
    at: datetime,
) -> Learner:
    """A new Learner with no Course, whose new Courses start with `engine`.

    `standing` is their User's Consent, and `existing` the Learner who already has this id, if any.
    Raises InvalidEntityId, LearnerExists, AwaitingMigration or ConsentRequired.
    """
    learner_id = entity_id(learner_id)
    if existing is not None:
        raise LearnerExists(existing)
    if is_awaiting_migration(standing, existing):
        raise AwaitingMigration
    if standing is ConsentStanding.NONE:
        raise ConsentRequired
    return Learner(id=learner_id, default_tutor_engine=engine, created_at=at)
