"""The onboarding services over in-memory repositories: what they load, and what they answer."""

from datetime import datetime, timedelta, timezone

import pytest

from app.domain.entity_id import IdTaken, InvalidEntityId
from app.identity.application.users import IdentityService, UserNotFound
from app.identity.domain.user import (
    Consent,
    ConsentExists,
    ConsentPredatesVersioning,
    ConsentStanding,
    User,
    UserExists,
)
from tests.onboarding_fakes import ConflictsOnce, InMemoryUserRepo

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
CONSENT_1 = "c1111111-1111-4111-8111-111111111111"
CONSENT_2 = "c2222222-2222-4222-9222-222222222222"
VERSION = "2026-09-17"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
LATER = START + timedelta(days=1)


class Clock:
    def __init__(self) -> None:
        self.time = START

    def __call__(self):
        return self.time


@pytest.fixture
def clock():
    return Clock()


@pytest.fixture
def users():
    return InMemoryUserRepo()


@pytest.fixture
def identity(users, clock):
    return IdentityService(users, now=clock)


class TestCreateUser:
    def test_a_new_user_is_stored(self, identity):
        assert identity.create_user(ANA) == User(ANA, START)
        assert identity.get_user(ANA) == User(ANA, START)

    @pytest.mark.parametrize("repeat", [ANA, ANA.upper()], ids=["same", "uppercase"])
    def test_a_repeat_is_refused_with_the_user(self, identity, clock, repeat):
        first = identity.create_user(ANA)
        clock.time = LATER
        with pytest.raises(UserExists) as refusal:
            identity.create_user(repeat)
        assert refusal.value.user == first

    def test_an_old_record_already_makes_them_a_user(self, identity, users):
        users.unversioned[ANA] = START
        with pytest.raises(UserExists) as refusal:
            identity.create_user(ANA)
        assert refusal.value.user.consent_standing is ConsentStanding.UNVERSIONED
        assert users.users == {}


class TestAcceptConsent:
    def test_a_consent_is_stored(self, identity):
        identity.create_user(ANA)
        assert identity.consent_standing(ANA) is ConsentStanding.NONE
        consent = identity.accept_consent(ANA, CONSENT_1, VERSION)
        assert consent == Consent(CONSENT_1, ANA, VERSION, START)
        assert identity.get_user(ANA).consents == (consent,)
        assert identity.consent_standing(ANA) is ConsentStanding.VERSIONED

    def test_consent_without_user(self, identity, users):
        with pytest.raises(UserNotFound):
            identity.accept_consent(ANA, CONSENT_1, VERSION)
        assert users.consents == {}

    def test_an_uppercase_repeat_is_refused_with_the_consent(self, identity):
        identity.create_user(ANA)
        first = identity.accept_consent(ANA, CONSENT_1, VERSION)
        with pytest.raises(ConsentExists) as refusal:
            # Another version, so only the id can match.
            identity.accept_consent(ANA.upper(), CONSENT_1.upper(), "2027-01-01")
        assert refusal.value.consent == first

    def test_an_uppercase_id_of_someone_elses_consent_is_taken(self, identity):
        identity.create_user(ANA)
        identity.create_user(BEN)
        identity.accept_consent(BEN, CONSENT_1, VERSION)
        with pytest.raises(IdTaken):
            identity.accept_consent(ANA, CONSENT_1.upper(), VERSION)

    def test_a_bad_consent_id_is_refused(self, identity):
        identity.create_user(ANA)
        with pytest.raises(InvalidEntityId):
            identity.accept_consent(ANA, "junk", VERSION)

    def test_a_user_whose_id_predates_the_id_rule_is_still_found(self, identity, users):
        users.unversioned["Smoke-Old-Id"] = START
        with pytest.raises(ConsentPredatesVersioning):
            identity.accept_consent("Smoke-Old-Id", CONSENT_1, VERSION)
        assert users.consents == {}


def test_someone_unknown_has_no_consent(identity):
    assert identity.get_user("nobody") is None
    assert identity.consent_standing("nobody") is ConsentStanding.NONE


class TestIdentityStorageConflict:
    """Another request saves between this one's look and its save."""

    def test_storage_conflict_gives_the_domain_answer_for_a_user(self, users, clock):
        rival = User(ANA, START)
        clock.time = LATER
        identity = IdentityService(ConflictsOnce(users, rival=rival), now=clock)
        with pytest.raises(UserExists) as refusal:
            identity.create_user(ANA)
        assert refusal.value.user == rival

    def test_storage_conflict_gives_the_domain_answer_for_a_consent(self, users, clock):
        users.add(User(ANA, START))
        rival = Consent(CONSENT_2, ANA, VERSION, START)
        clock.time = LATER
        identity = IdentityService(ConflictsOnce(users, rival_consent=rival), now=clock)
        with pytest.raises(ConsentExists) as refusal:
            identity.accept_consent(ANA, CONSENT_1, VERSION)
        assert refusal.value.consent == rival
