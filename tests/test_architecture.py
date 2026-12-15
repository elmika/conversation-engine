"""The layer contracts catch what they should, and say how to fix it.

The contracts are in pyproject.toml ([tool.importlinter]) and run through scripts/check_layers.py,
which is what `make check-layers` and CI call. Each test here plants one violation in a copy of
app/ and runs that script on it.
"""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
SCRIPT = ROOT / "scripts" / "check_layers.py"


def _check(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run([sys.executable, str(SCRIPT), str(root)], capture_output=True, text=True)


@pytest.fixture
def tree(tmp_path):
    """A copy of app/ and its contracts, safe to break."""
    shutil.copytree(ROOT / "app", tmp_path / "app", ignore=shutil.ignore_patterns("__pycache__"))
    shutil.copy(ROOT / "pyproject.toml", tmp_path)
    return tmp_path


def _plant(tree: Path, rel: str, statement: str) -> None:
    path = tree / rel
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(f"{text}\n{statement}\n", encoding="utf-8")


def test_the_code_keeps_every_contract():
    proc = _check(ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "rel, statement, contract",
    [
        # L1a → L1b, L2, API, including the files that split app/application/ in two
        ("app/domain/x.py", "import app.infra.logging", "layers"),
        ("app/domain/x.py", "from app.application import services", "layers"),
        ("app/application/ports.py", "import app.application.services", "layers"),
        ("app/application/use_cases.py", "import app.infra.persistence.db", "layers"),
        ("app/application/use_cases.py", "import app.learning.lesson_flow", "layers"),
        # L1b → L2, API
        ("app/application/services.py", "import app.learning.lesson_flow", "layers"),
        ("app/infra/persistence/x.py", "import app.learning.lesson_flow", "layers"),
        ("app/infra/x.py", "import app.api.schemas", "layers"),
        # L2 → API
        ("app/learning/x.py", "import app.main", "layers"),
        # Pure domain
        ("app/domain/x.py", "from pydantic import BaseModel", "pure-domain"),
        ("app/domain/x.py", "import os", "pure-domain"),
        ("app/learning/domain/x.py", "from sqlalchemy import select", "pure-domain"),
        # Learning domain
        ("app/learning/domain/x.py", "import app.application.ports", "learning-domain"),
        ("app/learning/domain/x.py", "import app.learning.flow_orchestrator", "learning-domain"),
    ],
)
def test_a_forbidden_import_fails_with_its_fix(tree, rel, statement, contract):
    _plant(tree, rel, statement)
    proc = _check(tree)
    assert proc.returncode == 1
    assert "Layer model" in proc.stdout
    assert f"How to fix [{contract}]" in proc.stdout


def test_a_new_sibling_module_is_off_limits_to_the_learning_domain(tree):
    _plant(tree, "app/learning/brand_new.py", "X = 1")
    _plant(tree, "app/learning/domain/x.py", "from app.learning.brand_new import X")
    proc = _check(tree)
    assert proc.returncode == 1
    assert "How to fix [learning-domain]" in proc.stdout


def test_the_learning_domain_may_import_itself_and_the_domain(tree):
    _plant(tree, "app/learning/domain/a.py", "from app.domain.history import trim_history")
    _plant(tree, "app/learning/domain/b.py", "from app.learning.domain import a")
    proc = _check(tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize("rel", ["app/courses/x.py", "app/x.py", "app/application/x.py"])
def test_a_file_outside_the_known_folders_fails_with_its_fix(tree, rel):
    (tree / rel).parent.mkdir(exist_ok=True)
    (tree / rel).parent.joinpath("__init__.py").touch()
    _plant(tree, rel, "X = 1")
    proc = _check(tree)
    assert proc.returncode == 1
    assert rel in proc.stdout
    assert "How to fix [known-folders]" in proc.stdout


def test_a_folder_without_init_fails_because_import_linter_skips_it(tree):
    (tree / "app/infra/persistence/__init__.py").unlink()
    proc = _check(tree)
    assert proc.returncode == 1
    assert "app/infra/persistence/" in proc.stdout
    assert "How to fix [missing-init]" in proc.stdout
