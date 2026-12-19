"""Onboarding routes: create a User, record their Consents, and say what they have done so far.

A refused creation answers with the entity that is already there (ADR 0008).
"""

import asyncio
from collections.abc import Callable
from typing import Annotated, Any, Optional, TypeVar

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel

from app.api.routes import get_identity_service, get_settings
from app.api.schemas import (
    ConsentCreateRequest,
    ConsentResponse,
    ConsentStatusResponse,
    UserCreateRequest,
    UserResponse,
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
from app.infra.slot_resolver_files import FileSlotResolver
from app.settings import Settings

onboarding_router = APIRouter()

Identity = Annotated[IdentityService, Depends(get_identity_service)]
T = TypeVar("T")


def _refused(status: int, code: str, message: str, **extra: Any) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, **extra})


def _already_exists(message: str, existing: Optional[BaseModel]) -> HTTPException:
    """The 409 for a taken id. `existing` is None when the entity is someone else's."""
    entity = existing.model_dump(mode="json") if existing else None
    return _refused(409, "already_exists", message, existing=entity)


async def _create(create: Callable[..., T], *args: str) -> T:
    """Run a service's creating method in a thread, and answer its refusals over HTTP."""
    try:
        return await asyncio.to_thread(create, *args)
    except InvalidEntityId as e:
        raise _refused(422, "invalid_id", str(e)) from e
    except UserNotFound as e:
        raise _refused(404, "user_not_found", str(e)) from e
    except UserExists as e:
        raise _already_exists(str(e), _user_response(e.user)) from e
    except ConsentExists as e:
        raise _already_exists(str(e), _consent_response(e.consent)) from e
    except IdTaken as e:
        raise _already_exists("This id is taken", None) from e
    except ConsentPredatesVersioning as e:
        message = "This User consented before consent screens had versions"
        raise _refused(409, "consent_predates_versioning", message) from e


def _user_response(user: User) -> UserResponse:
    return UserResponse(id=user.id, created_at=user.created_at)


def _consent_response(consent: Consent) -> ConsentResponse:
    return ConsentResponse(
        id=consent.id, consent_version=consent.version, accepted_at=consent.accepted_at
    )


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
    user_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> dict:
    """Return whether a learner profile exists for this user_id.

    Response: {"has_profile": bool}
    Frontend uses this to route new users to the setup flow.
    """
    resolver = FileSlotResolver(settings.sections_dir, user_id)
    has_profile = await asyncio.to_thread(resolver.exists, "user")
    return {"has_profile": has_profile}
