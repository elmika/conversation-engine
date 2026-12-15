"""The Framing rule: how many learner turns Framing needs.

Code counts learner turns to decide when Framing ends (ADR 0002), which only works if each reply
answers the question before it. Framing is part of Setup, not of a Session, so this stays outside
the Session aggregate.
"""

from __future__ import annotations

import app.infra  # noqa: F401  planted: must fail the layer contracts


def framing_turns_required_after(learner_turns: int, required: int, *, answered: bool) -> int:
    """The learner turns Framing needs, once the latest reply has been judged.

    A reply during Framing that doesn't answer the pending question means one more turn is
    required, so no question is skipped. `learner_turns` includes that reply. The reply that would
    end Framing, where `learner_turns` equals `required`, is still part of it. Any later one isn't,
    and never adds a turn.
    """
    if answered or learner_turns > required:
        return required
    return required + 1
