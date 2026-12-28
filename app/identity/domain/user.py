"""The User aggregate: a person, and every rule about the Consents they have given.

A refusal carries the entity that is already there, so the caller can answer with it (ADR 0008). The
current time is always passed in.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from enum import Enum
from typing import Optional

from app.domain.entity_id import IdTaken, entity_id


class ConsentStanding(str, Enum):
    """What kind of Consent a User has given, if any."""

    NONE = "none"
    # Only a record from before consent screens had versions.
    UNVERSIONED = "unversioned"
    VERSIONED = "versioned"


@dataclass(frozen=True)
class Consent:
    """A User's acceptance of one version of the consent screen."""

    id: str
    user_id: str
    version: str
    accepted_at: datetime


class UserExists(Exception):
    """This id already has a User."""

    def __init__(self, user: User) -> None:
        super().__init__("This User already exists")
        self.user = user


class ConsentExists(Exception):
    """This User already gave this Consent."""

    def __init__(self, consent: Consent) -> None:
        super().__init__("This Consent already exists")
        self.consent = consent


class ConsentPredatesVersioning(Exception):
    """This User's only Consent has no version, so they can't accept one yet."""


@dataclass(frozen=True)
class User:
    """A person, with the Consents they have given."""

    id: str
    created_at: datetime
    consents: tuple[Consent, ...] = ()
    unversioned_consent_at: Optional[datetime] = None

    @property
    def consent_standing(self) -> ConsentStanding:
        if self.consents:
            return ConsentStanding.VERSIONED
        if self.unversioned_consent_at is not None:
            return ConsentStanding.UNVERSIONED
        return ConsentStanding.NONE

    @property
    def has_consented(self) -> bool:
        """The consent check: any version counts, and so does a record from before versions."""
        return self.consent_standing is not ConsentStanding.NONE

    @property
    def consented_at(self) -> Optional[datetime]:
        """When this User first consented, or None if they haven't."""
        times = [consent.accepted_at for consent in self.consents]
        if self.unversioned_consent_at is not None:
            times.append(self.unversioned_consent_at)
        return min(times, default=None)

    def accept(
        self, consent_id: str, version: str, at: datetime, id_holder: Optional[Consent]
    ) -> Consent:
        """Accept a version of the consent screen, and return the new Consent to store.

        `id_holder` is the Consent that already has `consent_id`, whoever gave it. Raises
        ConsentExists if this User gave it or already accepted this version, and IdTaken if someone
        else gave it.
        """
        consent_id = entity_id(consent_id)
        if self.consent_standing is ConsentStanding.UNVERSIONED:
            raise ConsentPredatesVersioning
        if id_holder is not None:
            if id_holder.user_id != self.id:
                raise IdTaken
            raise ConsentExists(id_holder)
        for consent in self.consents:
            if consent.version == version:
                raise ConsentExists(consent)
        return Consent(id=consent_id, user_id=self.id, version=version, accepted_at=at)


def register_user(user_id: str, existing: Optional[User], at: datetime) -> User:
    """A new User with no Consent. `existing` is the User who already has this id, if any."""
    user_id = entity_id(user_id)
    if existing is not None:
        raise UserExists(existing)
    return User(id=user_id, created_at=at)
