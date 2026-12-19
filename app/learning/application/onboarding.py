"""Learners and their Courses: the port that stores them, and the service in front of it.

The service loads, asks the domain (app/learning/domain/) and saves. It decides no rule.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Optional, Protocol

from app.application.storage_conflict import settle_conflict
from app.domain.entity_id import entity_id, stored_id
from app.identity.application.users import IdentityService
from app.identity.domain.user import ConsentStanding
from app.learning.domain.learner import (
    Course,
    Learner,
    TutorEngine,
    choose_engine,
    enrol_learner,
    tutor_is_available,
)
from app.learning.domain.onboarding import OnboardingState, onboarding_state


class LearnerNotFound(LookupError):
    """No Learner has this id."""


class LearnerRepository(Protocol):
    """Where Learners and their Courses are kept.

    Each call is one whole transaction, so never call it from inside an open UnitOfWork. A save that
    clashes with a stored row saves nothing and raises StorageConflict.
    """

    def get(self, learner_id: str) -> Optional[Learner]:
        """Load a Learner with their Course, or None."""
        ...

    def course_by_id(self, course_id: str) -> Optional[Course]:
        """Load the Course with this id, whoever follows it, or None."""
        ...

    def add(self, learner: Learner) -> None:
        """Store a new Learner. Their Course is stored with `add_course`."""
        ...

    def add_course(self, course: Course) -> None:
        """Store a new Course and whose it is, both or neither."""
        ...


@dataclass(frozen=True)
class OnboardingStatus:
    """Where a person is in onboarding, with their Course and whether its Tutor can start."""

    onboarding: OnboardingState
    course: Optional[Course]
    tutor_available: bool


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class OnboardingService:
    """Create Learners and their Courses, and say how far a person is in onboarding.

    The creating methods let the domain's refusals through. Every id is put in its stored form
    before it is looked up, or an uppercase one would miss its row.
    """

    def __init__(
        self,
        learners: LearnerRepository,
        identity: IdentityService,
        platform_default: TutorEngine,
        now: Callable[[], datetime] = _utc_now,
    ) -> None:
        self._learners = learners
        self._identity = identity
        self._platform_default = platform_default
        self._now = now

    def create_learner(self, learner_id: str, engine: Optional[TutorEngine]) -> Learner:
        """Make a User who has consented a Learner.

        Without an `engine`, their default is the platform's. Raises InvalidEntityId, or a refusal
        from `enrol_learner`.
        """
        learner_id = entity_id(learner_id)
        default_engine = choose_engine(engine, self._platform_default)

        def attempt() -> Learner:
            standing = self._identity.consent_standing(learner_id)
            existing = self._learners.get(learner_id)
            learner = enrol_learner(learner_id, standing, existing, default_engine, self._now())
            self._learners.add(learner)
            return learner

        return settle_conflict(attempt)

    def create_course(
        self, learner_id: str, course_id: str, engine: Optional[TutorEngine]
    ) -> Course:
        """Start a Learner's Course.

        Raises LearnerNotFound, InvalidEntityId, or a refusal from `Learner.start_course`.
        """
        learner_id = stored_id(learner_id)
        course_id = entity_id(course_id)

        def attempt() -> Course:
            learner = self._learners.get(learner_id)
            if learner is None:
                raise LearnerNotFound("No Learner has this id")
            id_holder = self._learners.course_by_id(course_id)
            course = learner.start_course(course_id, engine, self._now(), id_holder)
            self._learners.add_course(course)
            return course

        return settle_conflict(attempt)

    def status(self, user_id: str) -> OnboardingStatus:
        """How far this person is in onboarding. An unknown id has every step missing."""
        user_id = stored_id(user_id)
        user = self._identity.get_user(user_id)
        standing = user.consent_standing if user else ConsentStanding.NONE
        learner = self._learners.get(user_id)
        course = learner.course if learner else None
        return OnboardingStatus(
            onboarding=onboarding_state(user is not None, standing, learner),
            course=course,
            tutor_available=tutor_is_available(course),
        )

    def can_start(self, user_id: str) -> bool:
        """Whether this person's Setup can start: only an Agent Course has to wait."""
        learner = self._learners.get(stored_id(user_id))
        return tutor_is_available(learner.course if learner else None)
