"""Lesson flow: maps a lesson phase to the prompt slug that drives it.

A lesson has three moments — introduction, core, closure — each its own
single-purpose prompt (see .notes/product-design.md "Lesson prompt architecture").

Which Phase a turn belongs to is the Session's own rule (Session.phase_at), never
inferred by the model. This module owns only the pure mapping from phase to prompt
slug (resolve_phase_prompt).
"""

from __future__ import annotations

from app.learning.domain.session import Phase

# Flows that have distinct per-phase prompts, keyed by the flow id stored on the
# conversation (`conversations.prompt_slug`). The flow id IS the intro prompt
# slug — "course-session-init" both names the flow and drives its opening turn.
#
# CORE is the required baseline of every flow: any phase without a dedicated
# prompt falls back to it. Any slug NOT listed here is a "flat" prompt (setup,
# default, ad-hoc admin prompts) where every phase resolves to that one slug.
_LESSON_FLOWS: dict[str, dict[Phase, str]] = {
    "course-session-init": {
        Phase.INTRO: "course-session-init",
        Phase.CORE: "course-session-core",
        Phase.CLOSURE: "course-session-closure",
    },
}


def is_lesson_flow(flow_slug: str) -> bool:
    """True if the slug names a multi-phase lesson flow (vs. a flat prompt)."""
    return flow_slug in _LESSON_FLOWS


def resolve_phase_prompt(flow_slug: str, phase: Phase) -> str:
    """Return the prompt slug driving `phase` of `flow_slug`.

    Flat (non-lesson) prompts resolve every phase to the slug itself, so the
    caller can treat all conversations uniformly. Lesson phases without a
    dedicated prompt fall back to the flow's CORE prompt.
    """
    flow = _LESSON_FLOWS.get(flow_slug)
    if flow is None:
        return flow_slug
    return flow.get(phase) or flow[Phase.CORE]
