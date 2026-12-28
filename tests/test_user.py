"""The User and their Consents: every rule Identity holds, with no fakes."""

from datetime import datetime, timedelta, timezone

import pytest

from app.domain.entity_id import IdTaken, InvalidEntityId
from app.identity.domain.user import (
    Consent,
    ConsentExists,
    ConsentPredatesVersioning,
    ConsentStanding,
    User,
    UserExists,
    register_user,
)

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
CONSENT_1 = "11111111-1111-4111-8111-111111111111"
CONSENT_2 = "22222222-2222-4222-9222-222222222222"
UUID_V7 = "017f22e2-79b0-7cc3-98c4-dc0c0c07398f"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
LATER = START + timedelta(days=1)

FIRST_CONSENT = Consent(CONSENT_1, ANA, "2026-09-17", START)


def _user(**overrides) -> User:
    return User(**{"id": ANA, "created_at": START} | overrides)


class TestRegister:
    def test_a_new_user_has_no_consent(self):
        user = register_user(ANA, None, START)
        assert user == User(ANA, START, consents=(), unversioned_consent_at=None)
        assert user.consent_standing is ConsentStanding.NONE

    def test_the_id_is_stored_in_lowercase(self):
        assert register_user(ANA.upper(), None, START).id == ANA

    def test_creating_with_a_bad_id_is_refused(self):
        with pytest.raises(InvalidEntityId):
            register_user(UUID_V7, None, START)

    def test_taken_id_returns_the_user(self):
        existing = _user(consents=(FIRST_CONSENT,))
        with pytest.raises(UserExists) as refusal:
            register_user(ANA, existing, LATER)
        assert refusal.value.user is existing


class TestAccept:
    def test_accepting_gives_a_consent_to_that_version(self):
        consent = _user().accept(CONSENT_1, "2026-09-17", LATER, None)
        assert consent == Consent(CONSENT_1, ANA, "2026-09-17", LATER)

    def test_accepting_with_a_bad_id_is_refused(self):
        with pytest.raises(InvalidEntityId):
            _user().accept(UUID_V7, "2026-09-17", START, None)

    def test_same_version_twice_returns_the_first(self):
        user = _user(consents=(FIRST_CONSENT,))
        with pytest.raises(ConsentExists) as refusal:
            user.accept(CONSENT_2, "2026-09-17", LATER, None)
        assert refusal.value.consent is FIRST_CONSENT

    def test_a_new_version_is_a_second_consent(self):
        user = _user(consents=(FIRST_CONSENT,))
        consent = user.accept(CONSENT_2, "2027-01-01", LATER, None)
        assert consent == Consent(CONSENT_2, ANA, "2027-01-01", LATER)

    def test_own_consent_id_for_another_version_returns_that_consent(self):
        user = _user(consents=(FIRST_CONSENT,))
        with pytest.raises(ConsentExists) as refusal:
            user.accept(CONSENT_1, "2027-01-01", LATER, FIRST_CONSENT)
        assert refusal.value.consent is FIRST_CONSENT

    def test_consent_id_of_another_user_reveals_nothing(self):
        bens = Consent(CONSENT_1, BEN, "2026-09-17", START)
        with pytest.raises(IdTaken) as refusal:
            _user().accept(CONSENT_1, "2026-09-17", LATER, bens)
        assert BEN not in str(refusal.value)
        assert refusal.value.args == ()
        assert vars(refusal.value) == {}

    def test_unversioned_consent_blocks_accept(self):
        user = _user(unversioned_consent_at=START)
        with pytest.raises(ConsentPredatesVersioning):
            user.accept(CONSENT_1, "2026-09-17", LATER, None)

    def test_a_migrated_user_can_accept_a_new_version(self):
        # The migration adds a versioned Consent and leaves the old record in place.
        user = _user(consents=(FIRST_CONSENT,), unversioned_consent_at=START)
        assert user.accept(CONSENT_2, "2027-01-01", LATER, None).version == "2027-01-01"


@pytest.mark.parametrize(
    "consents, unversioned_at, standing",
    [
        ((), None, ConsentStanding.NONE),
        ((), START, ConsentStanding.UNVERSIONED),
        ((FIRST_CONSENT,), None, ConsentStanding.VERSIONED),
        ((FIRST_CONSENT,), START, ConsentStanding.VERSIONED),
    ],
)
def test_consent_standing(consents, unversioned_at, standing):
    user = _user(consents=consents, unversioned_consent_at=unversioned_at)
    assert user.consent_standing is standing


@pytest.mark.parametrize(
    "consents, unversioned_at, consented, since",
    [
        ((), None, False, None),
        ((), START, True, START),
        ((FIRST_CONSENT,), None, True, START),
        ((Consent(CONSENT_1, ANA, "any-version", LATER),), None, True, LATER),
        ((Consent(CONSENT_1, ANA, "any-version", LATER),), START, True, START),
        ((Consent(CONSENT_2, ANA, "2027-01-01", LATER), FIRST_CONSENT), None, True, START),
    ],
)
def test_any_consent_opens_the_gate(consents, unversioned_at, consented, since):
    """Any version or an old record will do, and the first one counts as when they consented."""
    user = _user(consents=consents, unversioned_consent_at=unversioned_at)
    assert user.has_consented is consented
    assert user.consented_at == since


def test_a_consent_cannot_be_changed():
    with pytest.raises(AttributeError):
        FIRST_CONSENT.version = "2027-01-01"
