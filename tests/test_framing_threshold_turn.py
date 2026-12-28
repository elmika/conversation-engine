"""The turn that would end Framing, observed through the streaming route.

On that turn the Framing check runs before the reply, to choose between one more Framing turn and
the Outline Proposal. These tests share the harness of the after-turn sequence tests.
"""

from tests import test_after_turn_sequence as sequence

start = sequence.start

FRAMING = sequence.FRAMING
REPLY = sequence.REPLY


def _seed_three_answers() -> None:
    """Framing needs 4 answers, so the next turn is the threshold turn."""
    sequence._seed(prompt_slug="user-profile-collection", learner_turns=3)


def test_known_bug_an_unanswered_question_on_the_threshold_turn_adds_two_framing_turns(start):
    """Known bug, pinned as it is today, not as it should be.

    One unanswered question should add one Framing turn. The check before the reply adds it, which
    puts the Setup back in Framing, so the after-turn check judges the same message and adds
    another.
    """
    _seed_three_answers()
    llm = sequence.ScriptedLLM(framing="NO")
    client = start(llm)

    events = sequence._send(client, "what skill are you referring to?")

    assert sequence._prompt_used(events) == "user-profile-collection"
    assert llm.calls == [FRAMING, REPLY, FRAMING]
    assert sequence._stored()["framing_turns_required"] == 6


def test_an_answer_on_the_threshold_turn_moves_to_the_outline_proposal(start):
    _seed_three_answers()
    llm = sequence.ScriptedLLM(framing="YES")
    client = start(llm)

    events = sequence._send(client, "20 minutes")

    assert sequence._prompt_used(events) == "course-outline-proposal"
    assert llm.calls == [FRAMING, REPLY]  # Framing is over, so no check after the reply
    assert sequence._stored()["framing_turns_required"] is None
