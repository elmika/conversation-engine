"""The Learner aggregate: who may become a Learner, and the one Course they may start."""

from dataclasses import FrozenInstanceError
from datetime import datetime, timedelta, timezone

import pytest

from app.domain.entity_id import IdTaken, InvalidEntityId
from app.identity.domain.user import ConsentStanding
from app.learning.domain.learner import (
    AwaitingMigration,
    ConsentRequired,
    Course,
    CourseExists,
    Learner,
    LearnerExists,
    TutorEngine,
    choose_engine,
    enrol_learner,
    tutor_is_available,
)

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
COURSE_1 = "c1111111-1111-4111-8111-111111111111"
COURSE_2 = "c2222222-2222-4222-9222-222222222222"
UUID_V1 = "3f2b8c1e-9d4a-1c6b-8e2f-1a2b3c4d5e6f"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
LATER = START + timedelta(days=1)

SCRIPTED, AGENT = TutorEngine.SCRIPTED, TutorEngine.AGENT
VERSIONED = ConsentStanding.VERSIONED


def learner(course=None, engine=SCRIPTED, learner_id=ANA):
    return Learner(learner_id, engine, START, course)


@pytest.mark.parametrize("bad_id", ["junk", UUID_V1], ids=["no uuid", "uuid v1"])
def test_creating_with_a_bad_id_is_refused(bad_id):
    with pytest.raises(InvalidEntityId):
        enrol_learner(bad_id, VERSIONED, None, SCRIPTED, START)


def test_a_new_learner_has_a_lowercase_id_and_no_course():
    enrolled = enrol_learner(ANA.upper(), VERSIONED, None, SCRIPTED, START)
    assert enrolled == Learner(id=ANA, default_tutor_engine=SCRIPTED, created_at=START, course=None)


def test_no_consent_no_learner():
    with pytest.raises(ConsentRequired):
        enrol_learner(ANA, ConsentStanding.NONE, None, SCRIPTED, START)


def test_taken_id_returns_the_learner():
    existing = learner()
    with pytest.raises(LearnerExists) as refusal:
        enrol_learner(ANA, VERSIONED, existing, AGENT, LATER)
    assert refusal.value.learner is existing


def test_awaiting_migration_gets_no_learner():
    with pytest.raises(AwaitingMigration):
        enrol_learner(ANA, ConsentStanding.UNVERSIONED, None, SCRIPTED, START)


@pytest.mark.parametrize(
    ("requested", "platform_default", "stored"),
    [(None, SCRIPTED, SCRIPTED), (None, AGENT, AGENT), (AGENT, SCRIPTED, AGENT)],
)
def test_default_engine_is_stored(requested, platform_default, stored):
    engine = choose_engine(requested, platform_default)
    enrolled = enrol_learner(ANA, VERSIONED, None, engine, START)
    assert enrolled.default_tutor_engine is stored


class TestStartCourse:
    def test_a_new_course(self):
        course = learner().start_course(COURSE_1.upper(), None, LATER, None)
        assert course == Course(COURSE_1, learner_id=ANA, tutor_engine=SCRIPTED, created_at=LATER)

    @pytest.mark.parametrize("bad_id", ["junk", UUID_V1], ids=["no uuid", "uuid v1"])
    def test_a_bad_course_id_is_refused(self, bad_id):
        with pytest.raises(InvalidEntityId):
            learner().start_course(bad_id, SCRIPTED, START, None)

    @pytest.mark.parametrize(
        ("requested", "learners_default", "stored"),
        [(None, SCRIPTED, SCRIPTED), (None, AGENT, AGENT), (AGENT, SCRIPTED, AGENT)],
    )
    def test_course_engine(self, requested, learners_default, stored):
        course = learner(engine=learners_default).start_course(COURSE_1, requested, START, None)
        assert course.tutor_engine is stored

    def test_course_engine_cannot_change(self):
        course = Course(COURSE_1, ANA, SCRIPTED, START)
        with pytest.raises(CourseExists) as refusal:
            learner(course).start_course(COURSE_1, AGENT, LATER, id_holder=course)
        assert refusal.value.course.tutor_engine is SCRIPTED
        with pytest.raises(FrozenInstanceError):
            course.tutor_engine = AGENT

    def test_second_course_returns_the_first(self):
        first = Course(COURSE_1, ANA, SCRIPTED, START)
        with pytest.raises(CourseExists) as refusal:
            learner(first).start_course(COURSE_2, None, LATER, id_holder=None)
        assert refusal.value.course is first

    @pytest.mark.parametrize("own_course", [None, Course(COURSE_2, ANA, SCRIPTED, START)])
    def test_course_id_of_another_learner_reveals_nothing(self, own_course):
        bens = Course(COURSE_1, BEN, AGENT, START)
        with pytest.raises(IdTaken) as refusal:
            learner(own_course).start_course(COURSE_1, None, LATER, id_holder=bens)
        assert (refusal.value.args, vars(refusal.value)) == ((), {})


@pytest.mark.parametrize(("engine", "available"), [(None, True), (SCRIPTED, True), (AGENT, False)])
def test_tutor_is_available(engine, available):
    course = Course(COURSE_1, ANA, engine, START) if engine else None
    assert tutor_is_available(course) is available
