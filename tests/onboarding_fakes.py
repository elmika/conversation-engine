"""In-memory repositories for the onboarding services.

Each refuses what its database table would, so it passes the same suite as the real one.
"""

from __future__ import annotations

from dataclasses import replace

from app.application.ports import StorageConflict
from app.identity.domain.user import User


class ConflictsOnce:
    """A repository where a rival's entity is saved just before our first save of that kind.

    Pass `rival` to lose the race in `add`, or `rival_<kind>` to lose it in `add_<kind>`.
    """

    def __init__(self, repo, **rivals) -> None:
        self._repo = repo
        self._rivals = {name.replace("rival", "add"): entity for name, entity in rivals.items()}

    def __getattr__(self, name):
        method = getattr(self._repo, name)
        if name in self._rivals:
            method(self._rivals.pop(name))
        return method


class InMemoryUserRepo:
    """UserRepo over dicts. `unversioned` holds the old consent records, by user id."""

    def __init__(self) -> None:
        self.users = {}
        self.consents = {}
        self.unversioned = {}

    def get(self, user_id):
        user = self.users.get(user_id)
        old = self.unversioned.get(user_id)
        if user is None and old is None:
            return None
        consents = tuple(c for c in self.consents.values() if c.user_id == user_id)
        user = user or User(id=user_id, created_at=old)
        return replace(user, consents=consents, unversioned_consent_at=old)

    def consent_by_id(self, consent_id):
        return self.consents.get(consent_id)

    def add(self, user):
        if user.id in self.users:
            raise StorageConflict
        self.users[user.id] = user

    def add_consent(self, consent):
        same_version = any(
            (c.user_id, c.version) == (consent.user_id, consent.version)
            for c in self.consents.values()
        )
        if consent.id in self.consents or same_version:
            raise StorageConflict
        self.consents[consent.id] = consent


class InMemoryLearnerRepo:
    """LearnerRepository over dicts."""

    def __init__(self) -> None:
        self.learners = {}
        self.courses = {}

    def get(self, learner_id):
        learner = self.learners.get(learner_id)
        own = (c for c in self.courses.values() if c.learner_id == learner_id)
        return replace(learner, course=next(own, None)) if learner else None

    def course_by_id(self, course_id):
        return self.courses.get(course_id)

    def add(self, learner):
        if learner.id in self.learners:
            raise StorageConflict
        self.learners[learner.id] = learner

    def add_course(self, course):
        has_one = any(c.learner_id == course.learner_id for c in self.courses.values())
        if course.id in self.courses or has_one:
            raise StorageConflict
        self.courses[course.id] = course
