"""A single file in [tool.mutmut] source_paths gets its own score, like a layer's folder."""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
from mutation_score import layer_scores  # noqa: E402

FILE = "app/infra/persistence/transaction.py"


def test_a_file_entry_scores_only_its_own_mutants():
    status = {
        "app.infra.persistence.transaction.x_as_utc__mutmut_1": "killed",
        "app.infra.persistence.transaction.x_as_utc__mutmut_2": "survived",
        "app.infra.persistence.db.x_get_session__mutmut_1": "survived",
    }
    (score,) = layer_scores(status, set(), [FILE])
    assert (score.killed, score.total) == (1, 2)
