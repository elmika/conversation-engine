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
from app.learning.application.onboarding import LearnerNotFound, OnboardingService
from app.learning.domain.learner import (
    AwaitingMigration,
    ConsentRequired,
    Course,
    CourseExists,
    Learner,
    LearnerExists,
    TutorEngine,
)
from app.learning.domain.onboarding import OnboardingState
from tests.onboarding_fakes import ConflictsOnce, InMemoryLearnerRepo, InMemoryUserRepo

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
CONSENT_1 = "c1111111-1111-4111-8111-111111111111"
CONSENT_2 = "c2222222-2222-4222-9222-222222222222"
COURSE_1 = "c3333333-3333-4333-8333-333333333333"
COURSE_2 = "c4444444-4444-4444-9444-444444444444"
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


class TestIdentityReads:
    def test_an_uppercase_id_finds_the_user(self, identity):
        user = identity.create_user(ANA)
        identity.accept_consent(ANA, CONSENT_1, VERSION)
        assert identity.get_user(ANA.upper()).id == user.id
        assert identity.consent_standing(ANA.upper()) is ConsentStanding.VERSIONED

    def test_an_id_from_before_the_id_rule_is_looked_up_unchanged(self, identity, users):
        users.unversioned["Smoke-Old-Id"] = START
        assert identity.get_user("Smoke-Old-Id").id == "Smoke-Old-Id"
        assert identity.consent_standing("Smoke-Old-Id") is ConsentStanding.UNVERSIONED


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


@pytest.fixture
def learners():
    return InMemoryLearnerRepo()


@pytest.fixture
def onboarding(learners, identity, clock):
    return OnboardingService(learners, identity, TutorEngine.SCRIPTED, now=clock)


@pytest.fixture
def consent_to(identity):
    """Make someone a User who has consented."""

    def consent(user_id, consent_id=CONSENT_1):
        identity.create_user(user_id)
        identity.accept_consent(user_id, consent_id, VERSION)

    return consent


class TestCreateLearner:
    def test_a_new_learner_is_stored_with_the_platform_default(
        self, onboarding, learners, consent_to
    ):
        consent_to(ANA)
        learner = onboarding.create_learner(ANA, None)
        assert learner == Learner(ANA, TutorEngine.SCRIPTED, START)
        assert learners.get(ANA) == learner

    def test_the_engine_asked_for_wins(self, onboarding, consent_to):
        consent_to(ANA)
        learner = onboarding.create_learner(ANA, TutorEngine.AGENT)
        assert learner.default_tutor_engine is TutorEngine.AGENT

    def test_without_consent_nothing_is_stored(self, onboarding, identity, learners):
        identity.create_user(ANA)
        with pytest.raises(ConsentRequired):
            onboarding.create_learner(ANA, None)
        assert learners.learners == {}

    def test_someone_awaiting_migration_is_refused(self, onboarding, users, learners):
        users.unversioned[ANA] = START
        with pytest.raises(AwaitingMigration):
            onboarding.create_learner(ANA, None)
        assert learners.learners == {}

    def test_an_uppercase_repeat_is_refused_with_the_learner(self, onboarding, consent_to, clock):
        consent_to(ANA)
        first = onboarding.create_learner(ANA, None)
        clock.time = LATER
        with pytest.raises(LearnerExists) as refusal:
            onboarding.create_learner(ANA.upper(), TutorEngine.AGENT)
        assert refusal.value.learner == first


class TestCreateCourse:
    def test_a_new_course_is_stored_with_the_learners_default(
        self, onboarding, learners, consent_to
    ):
        consent_to(ANA)
        onboarding.create_learner(ANA, TutorEngine.AGENT)
        course = onboarding.create_course(ANA, COURSE_1, None)
        assert course == Course(COURSE_1, ANA, TutorEngine.AGENT, START)
        assert learners.get(ANA).course == course

    def test_the_engine_asked_for_wins(self, onboarding, consent_to):
        consent_to(ANA)
        onboarding.create_learner(ANA, TutorEngine.AGENT)
        course = onboarding.create_course(ANA, COURSE_1, TutorEngine.SCRIPTED)
        assert course.tutor_engine is TutorEngine.SCRIPTED

    def test_course_without_learner(self, onboarding, learners, consent_to):
        consent_to(ANA)
        with pytest.raises(LearnerNotFound):
            onboarding.create_course(ANA, COURSE_1, None)
        assert learners.courses == {}

    def test_an_uppercase_repeat_is_refused_with_the_course(self, onboarding, consent_to, clock):
        consent_to(ANA)
        onboarding.create_learner(ANA, None)
        first = onboarding.create_course(ANA, COURSE_1, None)
        clock.time = LATER
        with pytest.raises(CourseExists) as refusal:
            onboarding.create_course(ANA.upper(), COURSE_1.upper(), None)
        assert refusal.value.course == first

    def test_an_uppercase_id_of_someone_elses_course_is_taken(self, onboarding, consent_to):
        consent_to(ANA)
        consent_to(BEN, CONSENT_2)
        onboarding.create_learner(ANA, None)
        onboarding.create_learner(BEN, None)
        onboarding.create_course(BEN, COURSE_1, None)
        with pytest.raises(IdTaken):
            onboarding.create_course(ANA, COURSE_1.upper(), None)

    def test_a_learner_whose_id_predates_the_id_rule_is_still_found(self, onboarding, learners):
        # As the migration will leave them.
        learners.add(Learner("Smoke-Old-Id", TutorEngine.SCRIPTED, START))
        course = onboarding.create_course("Smoke-Old-Id", COURSE_1, None)
        assert course.learner_id == "Smoke-Old-Id"


class TestStatus:
    def test_each_step_done_is_no_longer_missing(self, onboarding, identity):
        def missing():
            return onboarding.status(ANA).onboarding.missing

        assert missing() == ("user", "consent", "learner", "course")
        identity.create_user(ANA)
        assert missing() == ("consent", "learner", "course")
        identity.accept_consent(ANA, CONSENT_1, VERSION)
        assert missing() == ("learner", "course")
        onboarding.create_learner(ANA, None)
        assert missing() == ("course",)
        onboarding.create_course(ANA, COURSE_1, None)
        assert missing() == ()

    def test_without_a_learner_there_is_no_course_and_setup_can_start(self, onboarding):
        status = onboarding.status(ANA)
        assert (status.course, status.tutor_available) == (None, True)
        assert onboarding.can_start(ANA) is True

    @pytest.mark.parametrize(
        ("engine", "available"), [(TutorEngine.SCRIPTED, True), (TutorEngine.AGENT, False)]
    )
    def test_the_course_and_whether_its_tutor_is_available(
        self, onboarding, consent_to, engine, available
    ):
        consent_to(ANA)
        onboarding.create_learner(ANA, engine)
        course = onboarding.create_course(ANA, COURSE_1, None)
        status = onboarding.status(ANA)
        assert (status.course, status.tutor_available) == (course, available)
        assert onboarding.can_start(ANA) is available

    def test_someone_awaiting_migration(self, onboarding, users):
        users.unversioned["Smoke-Old-Id"] = START
        status = onboarding.status("Smoke-Old-Id")
        assert status.onboarding == OnboardingState(missing=(), awaiting_migration=True)
        assert onboarding.can_start("Smoke-Old-Id") is True

    def test_an_uppercase_id_reads_the_same_person(self, onboarding, consent_to):
        consent_to(ANA)
        onboarding.create_learner(ANA, TutorEngine.AGENT)
        onboarding.create_course(ANA, COURSE_1, None)
        assert onboarding.status(ANA.upper()) == onboarding.status(ANA)
        assert onboarding.can_start(ANA.upper()) is False


class TestLearningStorageConflict:
    """Another request saves between this one's look and its save."""

    def test_storage_conflict_gives_the_domain_answer_for_a_learner(
        self, learners, identity, consent_to, clock
    ):
        consent_to(ANA)
        rival = Learner(ANA, TutorEngine.AGENT, START)
        clock.time = LATER
        repo = ConflictsOnce(learners, rival=rival)
        onboarding = OnboardingService(repo, identity, TutorEngine.SCRIPTED, now=clock)
        with pytest.raises(LearnerExists) as refusal:
            onboarding.create_learner(ANA, None)
        assert refusal.value.learner == rival

    def test_storage_conflict_gives_the_domain_answer_for_a_course(self, learners, identity, clock):
        learners.add(Learner(ANA, TutorEngine.SCRIPTED, START))
        rival = Course(COURSE_2, ANA, TutorEngine.AGENT, START)
        clock.time = LATER
        repo = ConflictsOnce(learners, rival_course=rival)
        onboarding = OnboardingService(repo, identity, TutorEngine.SCRIPTED, now=clock)
        with pytest.raises(CourseExists) as refusal:
            onboarding.create_course(ANA, COURSE_1, None)
        assert refusal.value.course == rival
