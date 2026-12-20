"""One suite for every UserRepo adapter: the SQLAlchemy one and the in-memory one."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.application.ports import StorageConflict
from app.identity.domain.user import Consent, ConsentStanding, User
from app.identity.infra.models import Base, ConsentRecord
from app.identity.infra.repo_user import SQLAlchemyUserRepo
from tests.onboarding_fakes import InMemoryUserRepo

ANA = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f"
BEN = "a1b2c3d4-e5f6-4a7b-9c8d-0e1f2a3b4c5d"
CONSENT_1 = "11111111-1111-4111-8111-111111111111"
CONSENT_2 = "22222222-2222-4222-9222-222222222222"
CONSENT_3 = "33333333-3333-4333-8333-333333333333"

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
LATER = START + timedelta(days=1)

FIRST = Consent(CONSENT_1, ANA, "2026-09-17", START)


class SQLAlchemyStore:
    def __init__(self) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        self._make_session = sessionmaker(bind=engine, autoflush=False)
        self.users = SQLAlchemyUserRepo(self._make_session())

    def add_old_record(self, user_id, at):
        with self._make_session() as db:
            db.add(ConsentRecord(user_id=user_id, consented_at=at))
            db.commit()


class InMemoryStore:
    def __init__(self) -> None:
        self.users = InMemoryUserRepo()

    def add_old_record(self, user_id, at):
        self.users.unversioned[user_id] = at


@pytest.fixture(params=[SQLAlchemyStore, InMemoryStore], ids=["sqlalchemy", "in memory"])
def store(request):
    return request.param()


@pytest.fixture
def users(store):
    return store.users


def test_an_unknown_id_has_no_user(users):
    assert users.get(ANA) is None


def test_a_saved_user_comes_back(users):
    users.add(User(ANA, START))
    assert users.get(ANA) == User(ANA, START)


def test_a_user_comes_back_with_only_their_own_consents(users):
    second = Consent(CONSENT_2, ANA, "2027-01-01", LATER)
    bens = Consent(CONSENT_3, BEN, "2026-09-17", START)
    users.add(User(ANA, START))
    users.add(User(BEN, START))
    for consent in (FIRST, bens, second):
        users.add_consent(consent)
    assert users.get(ANA) == User(ANA, START, consents=(FIRST, second))


def test_a_consent_is_found_by_its_id(users):
    users.add(User(ANA, START))
    users.add_consent(FIRST)
    assert users.consent_by_id(CONSENT_1) == FIRST
    assert users.consent_by_id(CONSENT_2) is None


def test_an_old_record_alone_is_a_user_with_an_unversioned_consent(store):
    store.add_old_record("smoke-old-id", START)
    user = store.users.get("smoke-old-id")
    assert user == User("smoke-old-id", START, consents=(), unversioned_consent_at=START)
    assert user.consent_standing is ConsentStanding.UNVERSIONED


def test_an_old_record_stays_beside_a_versioned_consent(store):
    # What the migration leaves behind: all three rows.
    store.add_old_record(ANA, START)
    store.users.add(User(ANA, LATER))
    store.users.add_consent(Consent(CONSENT_1, ANA, "2026-09-17", LATER))
    user = store.users.get(ANA)
    assert (user.created_at, user.unversioned_consent_at) == (LATER, START)
    assert user.consent_standing is ConsentStanding.VERSIONED


def test_a_taken_user_id_hits_the_constraint(users):
    users.add(User(ANA, START))
    with pytest.raises(StorageConflict):
        users.add(User(ANA, LATER))
    assert users.get(ANA).created_at == START


def test_a_taken_consent_id_hits_the_constraint(users):
    users.add(User(ANA, START))
    users.add(User(BEN, START))
    users.add_consent(FIRST)
    with pytest.raises(StorageConflict):
        users.add_consent(Consent(CONSENT_1, BEN, "2026-09-17", LATER))
    assert users.consent_by_id(CONSENT_1) == FIRST


def test_stale_second_consent_hits_the_constraint(users):
    users.add(User(ANA, START))
    users.add_consent(FIRST)
    with pytest.raises(StorageConflict):
        users.add_consent(Consent(CONSENT_2, ANA, "2026-09-17", LATER))
    assert users.get(ANA).consents == (FIRST,)
