"""The Framing rule: when a learner's reply adds a Framing turn."""

import pytest

from app.learning.domain.framing import framing_turns_required_after


@pytest.mark.parametrize("learner_turns", [1, 3, 4, 5])
def test_an_answer_never_adds_a_turn(learner_turns):
    assert framing_turns_required_after(learner_turns, required=4, answered=True) == 4


@pytest.mark.parametrize("learner_turns", [1, 3])
def test_an_unanswered_question_adds_one_turn(learner_turns):
    assert framing_turns_required_after(learner_turns, required=4, answered=False) == 5


def test_the_turn_that_would_end_framing_still_counts_as_framing():
    assert framing_turns_required_after(4, required=4, answered=False) == 5


def test_a_requirement_already_extended_can_grow_again():
    assert framing_turns_required_after(5, required=5, answered=False) == 6


def test_nothing_is_added_once_framing_is_over():
    # Otherwise a request to refine the Outline Proposal would bring Framing back.
    assert framing_turns_required_after(5, required=4, answered=False) == 4
