"""`make mutation` scores each layer on its own (scripts/mutation_score.py)."""

import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from mutation_score import layer_scores, unscored_functions  # noqa: E402

LAYERS = ["app/learning/", "app/identity/"]


def _status(layer: str, killed: int, survived: int, no_tests: int = 0) -> dict[str, str]:
    results = ["killed"] * killed + ["survived"] * survived + ["no tests"] * no_tests
    return {f"app.{layer}.domain.m.x_f__mutmut_{i}": r for i, r in enumerate(results)}


def test_a_weak_layer_cannot_hide_behind_a_strong_one():
    status = _status("learning", 990, 10) | _status("identity", 8, 2)
    learning, identity = layer_scores(status, set(), LAYERS)
    assert learning.passes
    assert identity.score == 0.8
    assert not identity.passes


def test_the_bar_itself_passes_and_untested_code_counts_as_survived():
    assert layer_scores(_status("identity", 85, 15), set(), ["app/identity/"])[0].passes
    below = layer_scores(_status("identity", 84, 0, no_tests=16), set(), ["app/identity/"])[0]
    assert not below.passes


def test_equivalent_mutants_leave_only_their_own_layers_score():
    status = _status("learning", 9, 1) | _status("identity", 9, 1)
    equivalent = {"app.learning.domain.m.x_f__mutmut_9"}
    learning, identity = layer_scores(status, equivalent, LAYERS)
    assert learning.score == 1.0
    assert identity.score == 0.9


def test_decorated_functions_are_named_because_mutmut_skips_them():
    source = """
class User:
    @property
    def has_consented(self): ...
    @staticmethod
    def mutated(): ...
    def plain(self): ...
"""
    assert unscored_functions(source) == ["has_consented"]


def test_a_layer_with_nothing_to_score_is_an_error():
    with pytest.raises(ValueError, match="app/identity/ has no mutants to score"):
        layer_scores(_status("learning", 10, 0), set(), LAYERS)
