"""Onboarding routes: create a User, their Consents, Learner and Course, and say what's missing.

A refused creation answers with the entity that is already there (ADR 0008).
"""

import asyncio
from collections.abc import Callable
from typing import Annotated, Any, Optional, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.dependencies import get_identity_service, get_onboarding_service, get_settings
from app.api.schemas import (
    ConsentCreateRequest,
    ConsentResponse,
    ConsentStatusResponse,
    CourseCreateRequest,
    CourseResponse,
    CourseStatusSchema,
    LearnerCreateRequest,
    LearnerResponse,
    OnboardingStateSchema,
    UserCreateRequest,
    UserResponse,
    UserStatusResponse,
)
from app.domain.entity_id import IdTaken, InvalidEntityId
from app.identity.application.users import IdentityService, UserNotFound
from app.identity.domain.user import (
    Consent,
    ConsentExists,
    ConsentPredatesVersioning,
    User,
    UserExists,
)
from app.identity.infra.repo_user import SQLAlchemyUserRepo  # noqa: F401  PLANTED never merge
from app.infra.slot_resolver_files import FileSlotResolver
from app.learning.application.onboarding import (
    LearnerNotFound,
    OnboardingService,
    OnboardingStatus,
)
from app.learning.domain.learner import (
    AwaitingMigration,
    ConsentRequired,
    Course,
    CourseExists,
    Learner,
    LearnerExists,
)
from app.settings import Settings

onboarding_router = APIRouter()

Identity = Annotated[IdentityService, Depends(get_identity_service)]
Onboarding = Annotated[OnboardingService, Depends(get_onboarding_service)]
T = TypeVar("T")

# Refusals that always get the same answer: status, code and message.
_FIXED_REFUSALS: dict[type[Exception], tuple[int, str, str]] = {
    UserNotFound: (404, "user_not_found", "No User has this id"),
    LearnerNotFound: (404, "learner_not_found", "No Learner has this id"),
    ConsentRequired: (403, "consent_required", "A Learner must be a User who has consented"),
    ConsentPredatesVersioning: (
        409,
        "consent_predates_versioning",
        "This User consented before consent screens had versions",
    ),
    AwaitingMigration: (
        409,
        "awaiting_migration",
        "This person started before Learners existed, and the migration will create theirs",
    ),
}


def _refused(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, **extra})


def _already_exists(message: str, existing: Optional[BaseModel]) -> HTTPException:
    """The 409 for a taken id. `existing` is None when the entity is someone else's."""
    entity = existing.model_dump(mode="json") if existing else None
    return _refused(409, "already_exists", message, existing=entity)


async def _create(create: Callable[..., T], *args: Optional[str]) -> T:
    """Run a service's creating method in a thread, and answer its refusals over HTTP."""
    try:
        return await asyncio.to_thread(create, *args)
    except InvalidEntityId as e:
        raise _refused(422, "invalid_id", str(e)) from e
    except UserExists as e:
        raise _already_exists(str(e), _user_response(e.user)) from e
    except ConsentExists as e:
        raise _already_exists(str(e), _consent_response(e.consent)) from e
    except LearnerExists as e:
        raise _already_exists(str(e), _learner_response(e.learner)) from e
    except CourseExists as e:
        raise _already_exists(str(e), _course_response(e.course)) from e
    except IdTaken as e:
        raise _already_exists("This id is taken", None) from e
    except tuple(_FIXED_REFUSALS) as e:
        raise _refused(*_FIXED_REFUSALS[type(e)]) from e


def _user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, created_at=user.created_at)


def _consent_response(consent: Consent) -> ConsentResponse:
    return ConsentResponse(
        id=consent.id, consent_version=consent.version, accepted_at=consent.accepted_at
    )


def _learner_response(learner: Learner) -> LearnerResponse:
    return LearnerResponse(
        id=learner.id,
        default_tutor_engine=learner.default_tutor_engine,
        created_at=learner.created_at,
    )


def _course_response(course: Course) -> CourseResponse:
    return CourseResponse(
        id=course.id, tutor_engine=course.tutor_engine, created_at=course.created_at
    )


def _status_response(has_profile: bool, status: OnboardingStatus) -> UserStatusResponse:
    course = status.course and CourseStatusSchema(
        id=status.course.id,
        tutor_engine=status.course.tutor_engine,
        tutor_available=status.tutor_available,
    )
    onboarding = OnboardingStateSchema(
        missing=list(status.onboarding.missing),
        awaiting_migration=status.onboarding.awaiting_migration,
    )
    return UserStatusResponse(has_profile=has_profile, onboarding=onboarding, course=course)


@onboarding_router.post("/users", status_code=201)
async def create_user(body: UserCreateRequest, identity: Identity) -> UserResponse:
    """Create a User with the id the client made."""
    return _user_response(await _create(identity.create_user, body.id))


@onboarding_router.post("/u/{user_id}/consent", status_code=201)
async def accept_consent(
    user_id: str, body: ConsentCreateRequest, identity: Identity
) -> ConsentResponse:
    """Record that a User accepts a version of the consent screen."""
    consent = await _create(identity.accept_consent, user_id, body.id, body.consent_version)
    return _consent_response(consent)


@onboarding_router.post("/learners", status_code=201)
async def create_learner(body: LearnerCreateRequest, onboarding: Onboarding) -> LearnerResponse:
    """Make a User who has consented a Learner, under the same id."""
    learner = await _create(onboarding.create_learner, body.id, body.default_tutor_engine)
    return _learner_response(learner)


@onboarding_router.post("/learners/{learner_id}/courses", status_code=201)
async def create_course(
    learner_id: str, body: CourseCreateRequest, onboarding: Onboarding
) -> CourseResponse:
    """Start a Learner's one Course."""
    course = await _create(onboarding.create_course, learner_id, body.id, body.tutor_engine)
    return _course_response(course)


@onboarding_router.get("/u/{user_id}/consent")
async def get_consent_status(user_id: str, identity: Identity) -> ConsentStatusResponse:
    """Return whether this person has consented, and when they first did.

    The frontend asks before its root redirect: someone who hasn't consented sees the consent
    screen, and everyone else goes straight to chat.
    """
    user = await asyncio.to_thread(identity.get_user, user_id)
    consented_at = user.consented_at if user else None
    return ConsentStatusResponse(consented=consented_at is not None, consented_at=consented_at)


@onboarding_router.get("/u/{user_id}/status")
async def get_user_status(
    user_id: str, settings: Annotated[Settings, Depends(get_settings)], onboarding: Onboarding
) -> UserStatusResponse:
    """Return how far this person is: onboarding steps, their Course, and whether Setup is done.

    `has_profile` says a learner profile exists, so Setup is complete. The frontend uses it to
    route new users to the setup flow.
    """
    resolver = FileSlotResolver(settings.sections_dir, user_id)
    has_profile = await asyncio.to_thread(resolver.exists, "user")
    return _status_response(has_profile, await asyncio.to_thread(onboarding.status, user_id))
