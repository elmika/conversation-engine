"""How a service settles a StorageConflict."""

from __future__ import annotations

from collections.abc import Callable
from typing import TypeVar

from app.application.ports import StorageConflict

T = TypeVar("T")


def settle_conflict(attempt: Callable[[], T]) -> T:
    """Run `attempt` (load, ask the domain, save), and once more if its save lost a race.

    The second time it loads what the other request stored, so the domain refuses it exactly as it
    refuses a plain repeat. A second conflict in a row is no simple race, so it is raised.
    """
    try:
        return attempt()
    except StorageConflict:
        return attempt()
