"""Onboarding storage on the real engine: a file database, where two requests have two connections.

The other suites share one in-memory connection, so no lock or race can show there.
"""

from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from functools import partial
from threading import Barrier

import pytest
from sqlalchemy import event

import app.infra.persistence.db as db
from app.domain.entity_id import IdTaken
from app.identity.application.users import IdentityService
from app.identity.domain.user import Consent, ConsentExists, User, UserExists
from app.identity.infra.models import Base as IdentityBase
from app.identity.infra.repo_user import SQLAlchemyUserRepo
from app.learning.application.onboarding import OnboardingService
from app.learning.domain.learner import (
    Course,
    CourseExists,
    Learner,
    LearnerExists,
    TutorEngine,
)
from app.learning.infra.models import Base as LearningBase
from app.learning.infra.repo_learner import SQLAlchemyLearnerRepo

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
CONSENT_1 = "11111111-1111-4111-8111-111111111111"
CONSENT_2 = "22222222-2222-4222-9222-222222222222"
COURSE_1 = "c1111111-1111-4111-8111-111111111111"
COURSE_2 = "c2222222-2222-4222-9222-222222222222"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


@pytest.fixture
def open_session(tmp_path):
    """Open sessions on a file database made by the app's own init_engine."""
    saved = db._engine, db.SessionLocal
    db._engine = db.SessionLocal = None
    sessions = []

    def open_one():
        sessions.append(db.SessionLocal())
        return sessions[-1]

    try:
        db.init_engine(f"sqlite:///{tmp_path}/onboarding.db")

        @event.listens_for(db.get_engine(), "connect")
        def _give_up_on_a_lock_quickly(dbapi_connection, _record):
            dbapi_connection.execute("PRAGMA busy_timeout=2000")  # the app waits 30 s

        IdentityBase.metadata.create_all(db.get_engine())
        LearningBase.metadata.create_all(db.get_engine())
        yield open_one
    finally:
        for session in sessions:
            session.close()
        db._engine, db.SessionLocal = saved


class BothDecideFirst:
    """A repository whose first save waits until the other request is about to save too."""

    def __init__(self, repo, barrier) -> None:
        self._repo = repo
        self._barrier = barrier

    def __getattr__(self, name):
        method = getattr(self._repo, name)
        if name.startswith("add") and self._barrier is not None:
            barrier, self._barrier = self._barrier, None
            barrier.wait(timeout=10)
        return method


def answer(call):
    """What a service call answers: the entity, or the refusal's type and what it carries."""
    try:
        return "created", call()
    except Exception as refusal:  # noqa: BLE001 - the refusal is the answer
        return type(refusal), vars(refusal)


def race(requests):
    """Run two requests at once. Return the winner's entity and the loser's answer and number."""
    with ThreadPoolExecutor(2) as pool:
        answers = list(pool.map(answer, requests))
    kinds = [kind for kind, _ in answers]
    assert kinds.count("created") == 1, answers
    winner = kinds.index("created")
    return answers[winner][1], answers[1 - winner], 1 - winner


@pytest.fixture
def identities(open_session):
    """Two IdentityServices that race, each on its own connection, and a third for afterwards."""
    barrier = Barrier(2)
    racing = [
        IdentityService(BothDecideFirst(SQLAlchemyUserRepo(open_session()), barrier))
        for _ in range(2)
    ]
    return racing, IdentityService(SQLAlchemyUserRepo(open_session()))


def test_two_simultaneous_users(identities):
    racing, later = identities
    user, loser, _ = race([partial(service.create_user, ANA) for service in racing])
    assert loser == (UserExists, {"user": user})
    assert loser == answer(lambda: later.create_user(ANA))


@pytest.mark.parametrize("ids", [(CONSENT_1, CONSENT_1), (CONSENT_1, CONSENT_2)])
def test_two_simultaneous_consents_to_one_version(identities, ids):
    racing, later = identities
    later.create_user(ANA)
    consent, loser, lost = race(
        [
            partial(service.accept_consent, ANA, consent_id, "2026-09-17")
            for service, consent_id in zip(racing, ids)
        ]
    )
    assert loser == (ConsentExists, {"consent": consent})
    assert loser == answer(lambda: later.accept_consent(ANA, ids[lost], "2026-09-17"))
    assert later.get_user(ANA).consents == (consent,)


def test_two_users_simultaneously_sending_one_consent_id(identities):
    racing, later = identities
    people = (ANA, BEN)
    for person in people:
        later.create_user(person)
    _, loser, lost = race(
        [
            partial(service.accept_consent, person, CONSENT_1, "2026-09-17")
            for service, person in zip(racing, people)
        ]
    )
    assert loser == (IdTaken, {})
    assert loser == answer(lambda: later.accept_consent(people[lost], CONSENT_1, "2026-09-17"))


@pytest.mark.parametrize(
    "read",
    [
        lambda users: users.get(ANA),
        lambda users: users.get("nobody"),
        lambda users: users.consent_by_id(CONSENT_1),
        lambda users: users.consent_by_id("nothing"),
    ],
    ids=["a user", "no user", "a consent", "no consent"],
)
def test_reading_users_leaves_no_lock(open_session, read):
    """Every transaction takes SQLite's write lock, so a read left open would block all writers."""
    users = SQLAlchemyUserRepo(open_session())
    users.add(User(ANA, START))
    users.add_consent(Consent(CONSENT_1, ANA, "2026-09-17", START))
    read(users)  # its session stays open, as it does for the rest of a request
    SQLAlchemyUserRepo(open_session()).add(User(BEN, START))


@pytest.fixture
def onboardings(open_session):
    """Two OnboardingServices that race, and a third for afterwards. Ana and Ben have consented."""
    barrier = Barrier(2)

    def service(wrap=lambda repo: repo):
        session = open_session()
        identity = IdentityService(SQLAlchemyUserRepo(session))
        learners = wrap(SQLAlchemyLearnerRepo(session))
        return OnboardingService(learners, identity, TutorEngine.SCRIPTED)

    users = SQLAlchemyUserRepo(open_session())
    for person, consent_id in ((ANA, CONSENT_1), (BEN, CONSENT_2)):
        users.add(User(person, START))
        users.add_consent(Consent(consent_id, person, "2026-09-17", START))
    return [service(lambda repo: BothDecideFirst(repo, barrier)) for _ in range(2)], service()


def test_two_simultaneous_learners(onboardings):
    racing, later = onboardings
    learner, loser, _ = race([partial(service.create_learner, ANA, None) for service in racing])
    assert loser == (LearnerExists, {"learner": learner})
    assert loser == answer(lambda: later.create_learner(ANA, None))


@pytest.mark.parametrize("ids", [(COURSE_1, COURSE_1), (COURSE_1, COURSE_2)])
def test_two_simultaneous_courses_for_one_learner(onboardings, ids):
    racing, later = onboardings
    later.create_learner(ANA, None)
    course, loser, lost = race(
        [
            partial(service.create_course, ANA, course_id, None)
            for service, course_id in zip(racing, ids)
        ]
    )
    assert loser == (CourseExists, {"course": course})
    assert loser == answer(lambda: later.create_course(ANA, ids[lost], None))
    assert later.status(ANA).course == course


def test_two_learners_simultaneously_sending_one_course_id(onboardings):
    racing, later = onboardings
    people = (ANA, BEN)
    for person in people:
        later.create_learner(person, None)
    _, loser, lost = race(
        [
            partial(service.create_course, person, COURSE_1, None)
            for service, person in zip(racing, people)
        ]
    )
    assert loser == (IdTaken, {})
    assert loser == answer(lambda: later.create_course(people[lost], COURSE_1, None))


@pytest.mark.parametrize(
    "read",
    [
        lambda learners: learners.get(ANA),
        lambda learners: learners.get("nobody"),
        lambda learners: learners.course_by_id(COURSE_1),
        lambda learners: learners.course_by_id("nothing"),
    ],
    ids=["a learner", "no learner", "a course", "no course"],
)
def test_reading_learners_leaves_no_lock(open_session, read):
    learners = SQLAlchemyLearnerRepo(open_session())
    learners.add(Learner(ANA, TutorEngine.SCRIPTED, START))
    learners.add_course(Course(COURSE_1, ANA, TutorEngine.SCRIPTED, START))
    read(learners)  # its session stays open, as it does for the rest of a request
    SQLAlchemyLearnerRepo(open_session()).add(Learner(BEN, TutorEngine.SCRIPTED, START))
