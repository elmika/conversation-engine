"""The repositories' shared transaction (app/infra/persistence/transaction.py), on its own.

The repository tests cover it through real rows. These pin each branch directly, so every
mutant of it has a test that tells it apart: a clash becomes StorageConflict, any other error
passes through unchanged, and the transaction always ends.
"""

import pytest
from sqlalchemy.exc import IntegrityError

from app.application.ports import StorageConflict
from app.infra.persistence.transaction import transaction


class _Session:
    def __init__(self) -> None:
        self.rollbacks = 0

    def rollback(self) -> None:
        self.rollbacks += 1


def _clash() -> IntegrityError:
    return IntegrityError("INSERT INTO learners ...", {}, Exception("UNIQUE constraint failed"))


def test_it_hands_back_the_session_and_ends_the_transaction():
    session = _Session()
    with transaction(session) as db:
        assert db is session
        assert session.rollbacks == 0
    assert session.rollbacks == 1


def test_a_clash_with_a_stored_row_becomes_storage_conflict():
    session = _Session()
    clash = _clash()
    with pytest.raises(StorageConflict) as raised:
        with transaction(session):
            raise clash
    assert raised.value.__cause__ is clash
    assert session.rollbacks == 1


def test_any_other_error_passes_through_unchanged():
    session = _Session()
    error = ValueError("not a clash")
    with pytest.raises(ValueError) as raised:
        with transaction(session):
            raise error
    assert raised.value is error
    assert session.rollbacks == 1
