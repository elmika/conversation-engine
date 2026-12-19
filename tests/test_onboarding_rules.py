"""Where a person is in onboarding: what is still missing, and who waits for the migration."""

from datetime import datetime, timezone

import pytest

from app.identity.domain.user import ConsentStanding
from app.learning.domain.learner import Course, Learner, TutorEngine, is_awaiting_migration
from app.learning.domain.onboarding import OnboardingState, onboarding_state

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)

COURSE = Course("c1111111-1111-4111-8111-111111111111", ANA, TutorEngine.SCRIPTED, START)
NEW_LEARNER = Learner(ANA, TutorEngine.SCRIPTED, START)
LEARNER_WITH_COURSE = Learner(ANA, TutorEngine.SCRIPTED, START, COURSE)

NONE, UNVERSIONED, VERSIONED = ConsentStanding


@pytest.mark.parametrize(
    ("standing", "learner", "awaiting"),
    [
        (NONE, None, False),
        (UNVERSIONED, None, True),
        (VERSIONED, None, False),
        (NONE, NEW_LEARNER, False),
        (UNVERSIONED, NEW_LEARNER, False),
        (VERSIONED, NEW_LEARNER, False),
    ],
)
def test_awaiting_migration(standing, learner, awaiting):
    assert is_awaiting_migration(standing, learner) is awaiting
    assert onboarding_state(True, standing, learner).awaiting_migration is awaiting


@pytest.mark.parametrize(
    ("user_exists", "standing", "learner", "missing"),
    [
        (False, NONE, None, ("user", "consent", "learner", "course")),
        (True, NONE, None, ("consent", "learner", "course")),
        (True, VERSIONED, None, ("learner", "course")),
        (True, VERSIONED, NEW_LEARNER, ("course",)),
        (True, VERSIONED, LEARNER_WITH_COURSE, ()),
        (True, UNVERSIONED, LEARNER_WITH_COURSE, ()),
    ],
    ids=["nobody", "user", "consented", "learner", "done", "done, old consent"],
)
def test_missing_steps(user_exists, standing, learner, missing):
    state = onboarding_state(user_exists, standing, learner)
    assert state == OnboardingState(missing=missing, awaiting_migration=False)


def test_awaiting_migration_misses_no_step():
    state = onboarding_state(True, UNVERSIONED, None)
    assert state == OnboardingState(missing=(), awaiting_migration=True)
