"""Consent: whether a User has agreed to the consent screen.

The port is what other layers and the API edge depend on; app/identity/infra/repo_consent.py
implements it. Today a Consent is one record per user id, with no versions; versions and the User
entity arrive with #47, in app/identity/domain (ADR 0011).
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional, Protocol


class ConsentRepo(Protocol):
    """Where Consents are kept."""

    def get_consented_at(self, user_id: str) -> Optional[datetime]:
        """When this User consented, or None if they haven't."""
        ...

    def has_consented(self, user_id: str) -> bool:
        """True if this User has a recorded Consent."""
        ...

    def record(self, user_id: str) -> None:
        """Record this User's Consent. Re-recording keeps the first timestamp."""
        ...


def has_consented(consents: ConsentRepo, user_id: str) -> bool:
    """The consent check: may this User start a conversation or be onboarded?"""
    return consents.has_consented(user_id)
