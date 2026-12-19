"""Where a person is in onboarding: User, then Consent, then Learner, then Course.

Each step is its own request, so a person can stop after any of them. The next visit asks what is
missing and completes it (ADR 0008).
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from app.identity.domain.user import ConsentStanding
from app.learning.domain.learner import Learner, is_awaiting_migration


@dataclass(frozen=True)
class OnboardingState:
    """The steps still missing, in the order to do them."""

    missing: tuple[str, ...]
    awaiting_migration: bool


def onboarding_state(
    user_exists: bool, standing: ConsentStanding, learner: Optional[Learner]
) -> OnboardingState:
    """What this person still has to do. Nothing, if the migration will do it for them."""
    if is_awaiting_migration(standing, learner):
        return OnboardingState(missing=(), awaiting_migration=True)
    done = {
        "user": user_exists,
        "consent": standing is not ConsentStanding.NONE,
        "learner": learner is not None,
        "course": learner is not None and learner.course is not None,
    }
    missing = tuple(step for step, is_done in done.items() if not is_done)
    return OnboardingState(missing=missing, awaiting_migration=False)
