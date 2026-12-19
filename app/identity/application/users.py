"""Users and their Consents: the port that stores them, and the service in front of it.

The service loads, asks the domain (app/identity/domain/user.py) and saves. It decides no rule.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Optional, Protocol

from app.application.storage_conflict import settle_conflict
from app.domain.entity_id import entity_id, stored_id
from app.identity.domain.user import Consent, ConsentStanding, User, register_user


class UserNotFound(LookupError):
    """No User has this id."""


class UserRepo(Protocol):
    """Where Users and their Consents are kept.

    Each call is one whole transaction, so never call it from inside an open UnitOfWork. A save that
    clashes with a stored row saves nothing and raises StorageConflict.
    """

    def get(self, user_id: str) -> Optional[User]:
        """Load a User with their Consents, or None.

        Someone with only a consent record from before versions is a User too, created when they
        consented.
        """
        ...

    def consent_by_id(self, consent_id: str) -> Optional[Consent]:
        """Load the Consent with this id, whoever gave it, or None."""
        ...

    def add(self, user: User) -> None:
        """Store a new User. Their Consents are stored with `add_consent`."""
        ...

    def add_consent(self, consent: Consent) -> None:
        """Store a new Consent."""
        ...


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


class IdentityService:
    """Create Users, record their Consents, and say whether they have consented.

    The creating methods let the domain's refusals through. They put an id in its stored form before
    looking it up, or an uppercase repeat would miss the row it repeats.
    """

    def __init__(self, users: UserRepo, now: Callable[[], datetime] = _utc_now) -> None:
        self._users = users
        self._now = now

    def create_user(self, user_id: str) -> User:
        """Create a User. Raises InvalidEntityId, or UserExists with the User already there."""
        user_id = entity_id(user_id)

        def attempt() -> User:
            user = register_user(user_id, self._users.get(user_id), self._now())
            self._users.add(user)
            return user

        return settle_conflict(attempt)

    def accept_consent(self, user_id: str, consent_id: str, version: str) -> Consent:
        """Record that a User accepts a version of the consent screen.

        Raises UserNotFound, InvalidEntityId, or a refusal from `User.accept`.
        """
        user_id = stored_id(user_id)
        consent_id = entity_id(consent_id)

        def attempt() -> Consent:
            user = self._users.get(user_id)
            if user is None:
                raise UserNotFound("No User has this id")
            id_holder = self._users.consent_by_id(consent_id)
            consent = user.accept(consent_id, version, self._now(), id_holder)
            self._users.add_consent(consent)
            return consent

        return settle_conflict(attempt)

    def get_user(self, user_id: str) -> Optional[User]:
        """Load a User, or None."""
        return self._users.get(user_id)

    def consent_standing(self, user_id: str) -> ConsentStanding:
        """What kind of Consent this person has given. NONE for an unknown id."""
        user = self._users.get(user_id)
        return user.consent_standing if user else ConsentStanding.NONE
