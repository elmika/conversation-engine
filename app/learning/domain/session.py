"""The Session aggregate: the one place that decides what a Session's state means.

Code owns a Session's state (ADR 0002). A Session holds the few values its Phase depends on and
every rule about them. The current time is always passed in.
"""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Optional

# Closure starts this long before the Session Length, so the Tutor can wrap up gracefully.
WIND_DOWN_BUFFER_MINUTES = 3

# How much longer a Session gets when the learner keeps going past Closure.
CONTINUE_EXTENSION_MINUTES = 10

# The lengths a learner may ask for during a Session. Anything outside is treated as nonsense
# ("11 years").
MIN_SESSION_MINUTES = 5
MAX_SESSION_MINUTES = 180

# Don't judge the Module Objective before the Session has had room to develop. This bounds cost
# (no check on the first turns) and prevents an early Closure.
OBJECTIVE_GUARD_MIN_TURNS = 4

# Assumed time for one question and answer. Only scales the minimum above to the Session Length.
MINUTES_PER_EXCHANGE = 2


class Phase(str, Enum):
    """One of a Session's three moments."""

    INTRO = "intro"
    CORE = "core"
    CLOSURE = "closure"


def is_time_over(
    elapsed_minutes: float,
    session_length_minutes: int,
    buffer_minutes: int = WIND_DOWN_BUFFER_MINUTES,
) -> bool:
    """True once the Session has entered its wind-down window."""
    return elapsed_minutes >= max(0, session_length_minutes - buffer_minutes)


def objective_guard_min_turns(session_length_minutes: Optional[int]) -> int:
    """Learner turns needed before the Module Objective may be checked.

    Grows with the Session Length, so a 30-minute Session can't close as early as a 10-minute one.
    There is no upper cap.
    """
    if not session_length_minutes:
        return OBJECTIVE_GUARD_MIN_TURNS
    return max(OBJECTIVE_GUARD_MIN_TURNS, session_length_minutes // MINUTES_PER_EXCHANGE)


class Session:
    """One sitting of teaching.

    Its state is read through properties and changed only through the methods that hold the rules.
    `changed_fields` names what those methods changed, so a save can leave the rest alone.
    """

    def __init__(
        self,
        *,
        id: str,
        started_at: Optional[datetime],
        length_minutes: Optional[int],
        objective_met: bool,
    ) -> None:
        self._id = id
        self._started_at = started_at
        self._length_minutes = length_minutes
        self._objective_met = objective_met
        self._loaded = self._state()

    @property
    def id(self) -> str:
        return self._id

    @property
    def started_at(self) -> Optional[datetime]:
        return self._started_at

    @property
    def length_minutes(self) -> Optional[int]:
        return self._length_minutes

    @property
    def objective_met(self) -> bool:
        return self._objective_met

    @property
    def changed_fields(self) -> set[str]:
        """Names of the properties that differ from when this Session was loaded."""
        return {name for name, value in self._state().items() if value != self._loaded[name]}

    def phase_at(self, now: datetime) -> Phase:
        """The Phase of a turn taken at `now`, for any turn after the opening one.

        The opening turn is always the Intro, and has its prompt picked before a Session exists.
        Closure starts on either trigger: time is over, or the Module Objective is met.
        """
        if self.is_time_over(now) or self._objective_met:
            return Phase.CLOSURE
        return Phase.CORE

    def is_time_over(self, now: datetime) -> bool:
        """False for a Session with no length or no known start: it never closes on time."""
        if not self._length_minutes or self._started_at is None:
            return False
        return is_time_over(self._elapsed_minutes(now), self._length_minutes)

    def change_length(self, minutes: int) -> None:
        """Set the Session Length the learner asked for.

        A request outside 5 to 180 minutes is ignored: the length stays as it is. These bounds
        apply only to a request, so keeping going may take a Session past them.
        """
        if MIN_SESSION_MINUTES <= minutes <= MAX_SESSION_MINUTES:
            self._length_minutes = minutes

    def may_check_objective(self, now: datetime, learner_turns: int) -> bool:
        """Whether it is worth asking if the Module Objective is met.

        Only in Core, since a Session already in Closure has nothing to gain, and only after
        enough learner turns for its length.
        """
        return self.phase_at(now) is Phase.CORE and learner_turns >= objective_guard_min_turns(
            self._length_minutes
        )

    def mark_objective_met(self) -> None:
        """Record that the Module Objective is met, so the next turn is Closure.

        Deliberately doesn't repeat `may_check_objective`: the answer takes time to arrive, and it
        still counts if the Session's time runs out meanwhile.
        """
        self._objective_met = True

    def keep_going(self, now: datetime) -> None:
        """Take the Session out of Closure, back to Core, because the learner wants to go on.

        Forgets that the Module Objective was met and gives the Session more time, as one change.
        The extra time counts from now if the Session Length has already passed. Otherwise the
        new length could still be in the past, and the next turn would close again.

        Raises ValueError if the Session is not in Closure or has no Session Length.
        """
        if self.phase_at(now) is not Phase.CLOSURE:
            raise ValueError("The Session is not in Closure")
        if self._length_minutes is None:
            raise ValueError("The Session has no Session Length to extend")
        self._objective_met = False
        self._length_minutes = int(
            max(self._length_minutes, self._elapsed_minutes(now)) + CONTINUE_EXTENSION_MINUTES
        )

    def _state(self) -> dict[str, object]:
        return {"length_minutes": self._length_minutes, "objective_met": self._objective_met}

    def _elapsed_minutes(self, now: datetime) -> float:
        if self._started_at is None:
            return 0.0
        return max(0.0, (now - self._started_at).total_seconds() / 60.0)
