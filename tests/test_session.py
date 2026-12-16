"""The Session aggregate: every rule about a Session's state, with no fakes."""

from datetime import datetime, timedelta, timezone

import pytest

from app.learning.domain.session import Phase, Session

START = datetime(2026, 1, 5, 9, 0, tzinfo=timezone.utc)


def _at(minutes: float) -> datetime:
    return START + timedelta(minutes=minutes)


def _session(**overrides) -> Session:
    return Session(
        **{"id": "s1", "started_at": START, "length_minutes": 25, "objective_met": False}
        | overrides
    )


class TestPhase:
    def test_core_while_time_remains(self):
        assert _session().phase_at(_at(21)) is Phase.CORE

    def test_closure_once_the_wind_down_window_opens(self):
        # The window opens 3 minutes before the Session Length.
        assert _session().phase_at(_at(22)) is Phase.CLOSURE

    def test_closure_once_the_objective_is_met_even_with_time_left(self):
        assert _session(objective_met=True).phase_at(_at(1)) is Phase.CLOSURE

    def test_time_is_never_over_without_a_length(self):
        assert _session(length_minutes=None).phase_at(_at(600)) is Phase.CORE

    def test_time_is_never_over_without_a_start(self):
        assert _session(started_at=None, length_minutes=1).phase_at(_at(600)) is Phase.CORE

    def test_a_session_starts_with_no_time_spent(self):
        # 4 minutes closes from minute 1: at its start the Session is still in Core.
        assert _session(length_minutes=4).phase_at(_at(0)) is Phase.CORE
        assert _session(length_minutes=4).phase_at(_at(-5)) is Phase.CORE

    def test_a_clock_behind_the_start_counts_as_no_time_spent(self):
        # A length inside the wind-down window is over from the first minute.
        assert _session(length_minutes=2).phase_at(_at(-5)) is Phase.CLOSURE


class TestKeepGoing:
    def test_reopens_a_session_whose_objective_was_met(self):
        session = _session(objective_met=True)
        session.keep_going(_at(5))
        assert session.objective_met is False
        assert session.length_minutes == 35
        assert session.phase_at(_at(5)) is Phase.CORE

    def test_extends_from_elapsed_time_when_the_length_has_already_passed(self):
        # Extending 25 by 10 would still be in the past at minute 60, and close again at once.
        session = _session()
        session.keep_going(_at(60))
        assert session.length_minutes == 70
        assert session.phase_at(_at(60)) is Phase.CORE

    def test_extends_by_whole_minutes(self):
        session = _session()
        session.keep_going(_at(60.9))
        assert session.length_minutes == 70

    def test_extends_from_the_length_when_the_start_is_unknown(self):
        session = _session(started_at=None, objective_met=True)
        session.keep_going(_at(60))
        assert session.length_minutes == 35

    def test_refuses_outside_closure(self):
        session = _session()
        with pytest.raises(ValueError, match="not in Closure"):
            session.keep_going(_at(5))
        assert session.length_minutes == 25

    def test_refuses_without_a_length_to_extend(self):
        session = _session(length_minutes=None, objective_met=True)
        with pytest.raises(ValueError, match="no Session Length"):
            session.keep_going(_at(5))
        assert session.objective_met is True


class TestChangeLength:
    @pytest.mark.parametrize("minutes", [5, 60, 180])
    def test_takes_a_length_from_5_to_180_minutes(self, minutes):
        session = _session()
        session.change_length(minutes)
        assert session.length_minutes == minutes

    @pytest.mark.parametrize("minutes", [4, 0, 181, 240, 660, -30])
    def test_out_of_range_yields_no_change(self, minutes):
        # e.g. "11 hours" worth of minutes is nonsense → keep current value.
        session = _session()
        session.change_length(minutes)
        assert session.length_minutes == 25
        assert session.changed_fields == set()


class TestMayCheckObjective:
    def test_allowed_in_core_once_there_are_enough_learner_turns(self):
        assert _session().may_check_objective(_at(10), learner_turns=12) is True

    def test_refused_once_the_objective_is_met(self):
        session = _session(objective_met=True)
        assert session.may_check_objective(_at(10), learner_turns=12) is False

    def test_refused_once_time_is_over(self):
        # The Session closes on time anyway.
        assert _session().may_check_objective(_at(22), learner_turns=12) is False

    @pytest.mark.parametrize(
        "length_minutes, turns_needed", [(5, 4), (8, 4), (10, 5), (25, 12), (30, 15), (60, 30)]
    )
    def test_a_longer_session_needs_more_learner_turns(self, length_minutes, turns_needed):
        session = _session(length_minutes=length_minutes)
        assert session.may_check_objective(_at(1), learner_turns=turns_needed - 1) is False
        assert session.may_check_objective(_at(1), learner_turns=turns_needed) is True

    def test_uses_a_length_changed_since_the_session_was_loaded(self):
        session = _session(length_minutes=8)
        session.change_length(60)
        assert session.may_check_objective(_at(1), learner_turns=4) is False


class TestMarkObjectiveMet:
    def test_moves_the_session_to_closure(self):
        session = _session()
        session.mark_objective_met()
        assert session.objective_met is True
        assert session.phase_at(_at(1)) is Phase.CLOSURE

    def test_changes_only_the_objective(self):
        session = _session()
        session.mark_objective_met()
        assert session.changed_fields == {"objective_met"}


class TestChangedFields:
    def test_nothing_changed_at_first(self):
        assert _session().changed_fields == set()

    def test_keeping_going_after_the_objective_was_met_changes_both(self):
        session = _session(objective_met=True)
        session.keep_going(_at(5))
        assert session.changed_fields == {"length_minutes", "objective_met"}

    def test_keeping_going_after_time_ran_out_changes_only_the_length(self):
        session = _session()
        session.keep_going(_at(30))
        assert session.changed_fields == {"length_minutes"}

    def test_changing_the_length_changes_only_the_length(self):
        session = _session()
        session.change_length(40)
        assert session.changed_fields == {"length_minutes"}

    def test_asking_for_the_current_length_changes_nothing(self):
        session = _session()
        session.change_length(25)
        assert session.changed_fields == set()
