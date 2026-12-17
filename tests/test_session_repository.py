"""One suite for every SessionRepository adapter: the UnitOfWork one and the in-memory one."""

from datetime import datetime, timedelta, timezone

import pytest
from sqlalchemy import create_engine
from sqlalchemy.orm import sessionmaker
from sqlalchemy.pool import StaticPool

from app.infra.persistence.db import Base
from app.infra.persistence.models import Conversation
from app.infra.persistence.unit_of_work import SQLAlchemyUnitOfWork
from app.learning.application.session_repository import (
    SessionRepository,
    UnitOfWorkSessionRepository,
    session_from_record,
)
from app.learning.domain.session import Phase

OWNER = "test-user"
START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)
SOON = START + timedelta(minutes=5)


class InMemorySessionRepository:
    """SessionRepository over a dict of conversation records."""

    def __init__(self) -> None:
        self.records: dict[str, dict] = {}

    def get(self, conversation_id):
        record = self.records.get(conversation_id)
        if record is None or record["session_length_minutes"] is None:
            return None
        return session_from_record(record, START)

    def save(self, session):
        record = self.records[session.id]
        if "length_minutes" in session.changed_fields:
            record["session_length_minutes"] = session.length_minutes
        if "objective_met" in session.changed_fields:
            record["objective_met"] = session.objective_met


class InMemoryStore:
    def __init__(self) -> None:
        self.sessions: SessionRepository = InMemorySessionRepository()

    def add(self, id, *, length, objective_met=False):
        self.sessions.records[id] = {
            "id": id,
            "session_length_minutes": length,
            "objective_met": objective_met,
        }

    def change_length(self, id, minutes):
        self.sessions.records[id]["session_length_minutes"] = minutes

    def meet_objective(self, id):
        self.sessions.records[id]["objective_met"] = True


class UnitOfWorkStore:
    def __init__(self) -> None:
        engine = create_engine(
            "sqlite://", connect_args={"check_same_thread": False}, poolclass=StaticPool
        )
        Base.metadata.create_all(engine)
        self._make_session = sessionmaker(bind=engine, autoflush=False)
        self.sessions: SessionRepository = UnitOfWorkSessionRepository(self.uow, OWNER)

    def uow(self):
        return SQLAlchemyUnitOfWork(self._make_session())

    def add(self, id, *, length, objective_met=False, user_id=OWNER):
        with self._make_session() as db:
            db.add(
                Conversation(
                    id=id,
                    user_id=user_id,
                    created_at=START,
                    prompt_slug="course-session-init",
                    session_length_minutes=length,
                    objective_met=objective_met,
                )
            )
            db.commit()

    def change_length(self, id, minutes):
        with self.uow() as uow:
            uow.repo.update_session_length(id, OWNER, minutes)
            uow.commit()

    def meet_objective(self, id):
        with self.uow() as uow:
            uow.repo.set_objective_met(id, OWNER)
            uow.commit()


@pytest.fixture(params=[UnitOfWorkStore, InMemoryStore], ids=["unit of work", "in memory"])
def store(request):
    return request.param()


def test_get_returns_the_stored_session(store):
    store.add("s1", length=25, objective_met=True)
    session = store.sessions.get("s1")
    assert (session.id, session.length_minutes, session.objective_met) == ("s1", 25, True)


def test_get_knows_when_the_session_started(store):
    store.add("s1", length=25)
    session = store.sessions.get("s1")
    assert session.phase_at(START + timedelta(minutes=21)) is Phase.CORE
    assert session.phase_at(START + timedelta(minutes=22)) is Phase.CLOSURE


def test_get_returns_none_for_an_unknown_id(store):
    assert store.sessions.get("nope") is None


def test_get_returns_none_for_a_conversation_that_is_not_a_session(store):
    store.add("setup", length=None)
    assert store.sessions.get("setup") is None


def test_saved_changes_come_back(store):
    store.add("s1", length=25, objective_met=True)
    session = store.sessions.get("s1")
    session.keep_going(SOON)
    store.sessions.save(session)

    stored = store.sessions.get("s1")
    assert (stored.length_minutes, stored.objective_met) == (35, False)


def test_save_does_not_overwrite_a_field_changed_since_get(store):
    store.add("s1", length=25)
    late = START + timedelta(minutes=30)
    session = store.sessions.get("s1")
    store.meet_objective("s1")
    session.keep_going(late)  # changes only the length
    store.sessions.save(session)

    stored = store.sessions.get("s1")
    assert (stored.length_minutes, stored.objective_met) == (40, True)


def test_marking_the_objective_met_keeps_a_length_changed_since_get(store):
    store.add("s1", length=25)
    session = store.sessions.get("s1")
    store.change_length("s1", 40)
    session.mark_objective_met()
    store.sessions.save(session)

    stored = store.sessions.get("s1")
    assert (stored.length_minutes, stored.objective_met) == (40, True)


def test_saving_an_unchanged_session_writes_nothing(store):
    store.add("s1", length=25)
    session = store.sessions.get("s1")
    store.change_length("s1", 40)
    store.sessions.save(session)
    assert store.sessions.get("s1").length_minutes == 40


def test_get_returns_none_for_another_users_session():
    store = UnitOfWorkStore()
    store.add("s1", length=25, user_id="someone-else")
    assert store.sessions.get("s1") is None


def test_a_record_without_a_start_or_an_id_builds_a_session_that_never_closes_on_time():
    session = session_from_record(None, None)
    assert (session.id, session.started_at, session.length_minutes) == ("", None, None)
    assert session.phase_at(START) is Phase.CORE


def test_a_start_without_a_timezone_is_read_as_utc():
    # SQLite drops the timezone of a stored datetime.
    session = session_from_record({"id": "s1"}, START.replace(tzinfo=None))
    assert session.started_at == START
