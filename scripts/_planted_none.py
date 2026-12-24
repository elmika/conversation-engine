"""PLANTED, never merge: two None errors that prove the type check trips (#97)."""

from __future__ import annotations

TREES: dict[str, tuple[str, ...]] = {"app": (".py",), "docs": (".md",)}


def planted_none(name: str, suffix: str) -> bool:
    """PLANTED: the shape of the bug in #96. mypy must report it."""
    suffixes = TREES.get(name)
    return bool(suffixes) and suffix in suffixes


def planted_ignored(name: str, suffix: str) -> bool:
    """PLANTED: the same error, hidden. mypy accepts it; the ignore count must not."""
    suffixes = TREES.get(name)
    return bool(suffixes) and suffix in suffixes  # type: ignore[operator]  # #97
