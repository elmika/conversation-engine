"""Route dependencies that more than one route file uses: settings, services, and the gates."""

from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.identity.application.users import IdentityService
from app.identity.infra.repo_user import SQLAlchemyUserRepo
from app.infra.persistence.db import get_session
from app.learning.application.onboarding import OnboardingService
from app.learning.domain.learner import TutorEngine
from app.learning.infra.repo_learner import SQLAlchemyLearnerRepo
from app.settings import Settings


def get_settings(request: Request) -> Settings:
    """Provide settings from app.state (injected in main lifespan)."""
    return request.app.state.settings


def get_identity_service(db: Annotated[Session, Depends(get_session)]) -> IdentityService:
    """Provide Identity's service for the current request session."""
    return IdentityService(SQLAlchemyUserRepo(db))


def get_onboarding_service(
    db: Annotated[Session, Depends(get_session)],
    identity: Annotated[IdentityService, Depends(get_identity_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> OnboardingService:
    """Provide Learning's onboarding service for the current request session."""
    platform_default = TutorEngine(settings.default_tutor_engine)
    return OnboardingService(SQLAlchemyLearnerRepo(db), identity, platform_default)


def require_consent(
    user_id: str, identity: Annotated[IdentityService, Depends(get_identity_service)]
) -> None:
    """Gate conversation-creation routes behind a recorded Consent.

    Defense in depth against the frontend gate being bypassed (e.g. a direct
    API call) — the UI is expected to have already recorded consent via
    POST /u/{user_id}/consent before ever reaching one of these routes.
    The gate stays here at the edge because Chat, the layer it guards, sits
    below Identity and can't know it (ADR 0011); the check is Identity's.
    """
    user = identity.get_user(user_id)
    if user is None or not user.has_consented:
        raise HTTPException(
            status_code=403,
            detail="Consent required before starting a conversation",
        )


def require_available_tutor(
    user_id: str, onboarding: Annotated[OnboardingService, Depends(get_onboarding_service)]
) -> None:
    """Stop a conversation on a Course whose Tutor doesn't exist yet.

    It answers 501 because the frontend reads a 403 as "no consent" and a 409 as "a conversation is
    already active". Like `require_consent`, it guards Chat from the edge (ADR 0011).
    """
    if not onboarding.can_start(user_id):
        raise HTTPException(
            status_code=501,
            detail={
                "code": "tutor_unavailable",
                "message": "The Tutor for this Course isn't available yet",
            },
        )
