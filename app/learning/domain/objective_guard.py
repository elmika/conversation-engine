"""Objective guard: has the current module's objective been met this session?

A single-purpose model guard (see .notes/product-design.md "Lesson prompt
architecture"). The Session owns *when* it runs (Session.may_check_objective in
app/learning/domain/session.py) and this module *how its verdict is parsed*; the
model owns only the yes/no judgment over the transcript. Pure Layer A — no I/O.
"""

from __future__ import annotations


def parse_objective_result(raw: str | None) -> bool:
    """True only if the guard clearly says YES; anything else (incl. unsure) is False."""
    return bool(raw) and raw.strip().upper().startswith("YES")  # type: ignore[union-attr]  # #147
