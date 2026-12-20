"""One suite for every LearnerRepository adapter: the SQLAlchemy one and the in-memory one."""

from dataclasses import replace
from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import StorageConflict
from app.learning.domain.learner import Course, Learner, TutorEngine
from app.learning.infra.models import Base
from app.learning.infra.repo_learner import SQLAlchemyLearnerRepo
from tests.onboarding_fakes import InMemoryLearnerRepo

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
COURSE_1 = "c1111111-1111-4111-8111-111111111111"
COURSE_2 = "c2222222-2222-4222-9222-222222222222"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
LATER = START + timedelta(days=1)

NEW_ANA = Learner(ANA, TutorEngine.AGENT, START)
NEW_BEN = Learner(BEN, TutorEngine.SCRIPTED, START)
ANAS_COURSE = Course(COURSE_1, ANA, TutorEngine.SCRIPTED, LATER)


def sqlalchemy_repo():
    engine = create_engine(
        "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
    )
    Base.metadata.create_all(engine)
    return SQLAlchemyLearnerRepo(sessionmaker(bind=engine, autoflush=False)())


@pytest.fixture(params=[sqlalchemy_repo, InMemoryLearnerRepo], ids=["sqlalchemy", "in memory"])
def learners(request):
    return request.param()


def test_an_unknown_id_has_no_learner(learners):
    learners.add(NEW_BEN)
    assert learners.get(ANA) is None


def test_a_saved_learner_comes_back(learners):
    learners.add(NEW_ANA)
    learners.add(NEW_BEN)
    assert learners.get(ANA) == NEW_ANA
    assert learners.get(ANA).default_tutor_engine is TutorEngine.AGENT


def test_a_learner_comes_back_with_only_their_own_course(learners):
    bens_course = Course(COURSE_2, BEN, TutorEngine.AGENT, LATER)
    learners.add(NEW_ANA)
    learners.add(NEW_BEN)
    learners.add_course(bens_course)
    assert learners.get(ANA) == NEW_ANA
    learners.add_course(ANAS_COURSE)
    assert learners.get(ANA) == replace(NEW_ANA, course=ANAS_COURSE)
    assert learners.get(BEN) == replace(NEW_BEN, course=bens_course)


def test_a_course_is_found_by_its_id(learners):
    learners.add(NEW_ANA)
    learners.add_course(ANAS_COURSE)
    assert learners.course_by_id(COURSE_1) == ANAS_COURSE
    assert learners.course_by_id(COURSE_1).tutor_engine is TutorEngine.SCRIPTED
    assert learners.course_by_id(COURSE_2) is None


def test_a_taken_learner_id_hits_the_constraint(learners):
    learners.add(NEW_ANA)
    with pytest.raises(StorageConflict):
        learners.add(replace(NEW_ANA, created_at=LATER))
    assert learners.get(ANA) == NEW_ANA


def test_a_taken_course_id_hits_the_constraint(learners):
    learners.add(NEW_ANA)
    learners.add(NEW_BEN)
    learners.add_course(ANAS_COURSE)
    with pytest.raises(StorageConflict):
        learners.add_course(replace(ANAS_COURSE, learner_id=BEN))
    assert learners.course_by_id(COURSE_1) == ANAS_COURSE
    assert learners.get(BEN) == NEW_BEN


def test_stale_second_course_hits_the_constraint(learners):
    learners.add(NEW_ANA)
    learners.add(NEW_BEN)
    learners.add_course(ANAS_COURSE)
    with pytest.raises(StorageConflict):
        learners.add_course(replace(ANAS_COURSE, id=COURSE_2))
    assert learners.get(ANA).course == ANAS_COURSE
    # The refused Course left nothing behind, so its id is still free.
    learners.add_course(replace(ANAS_COURSE, id=COURSE_2, learner_id=BEN))


def test_no_foreign_key_leaves_learning():
    """Layers share an id, never a foreign key (ADR 0007)."""
    targets = {
        key.target_fullname for table in Base.metadata.tables.values() for key in table.foreign_keys
    }
    assert targets == {"learners.id", "courses.id"}
