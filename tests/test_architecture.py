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
    """Append `statement` to a file, creating it and any missing package (with __init__.py)."""
    path = tree / rel
    for folder in reversed(path.relative_to(tree).parents[:-1]):
        (tree / folder).mkdir(exist_ok=True)
        (tree / folder / "__init__.py").touch()
    text = path.read_text(encoding="utf-8") if path.exists() else ""
    path.write_text(f"{text}\n{statement}\n", encoding="utf-8")


def test_the_code_keeps_every_contract():
    proc = _check(ROOT)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "rel, statement, contract",
    [
        # A lower layer imports a higher one: Chat → Identity, Learning, API edge
        ("app/application/services.py", "import app.learning.domain.lesson_flow", "layers"),
        ("app/infra/persistence/x.py", "import app.identity.application.consent", "layers"),
        ("app/infra/x.py", "import app.api.schemas", "layers"),
        # Identity → Learning, Learning → API edge
        ("app/identity/application/x.py", "import app.learning.domain.session", "layers"),
        ("app/learning/application/x.py", "import app.main", "layers"),
        # Chat's rings
        ("app/domain/x.py", "import app.infra.logging", "chat-rings"),
        ("app/domain/x.py", "from app.application import services", "chat-rings"),
        ("app/application/use_cases.py", "import app.infra.persistence.db", "chat-rings"),
        # Identity's and Learning's rings
        ("app/learning/domain/x.py", "import app.learning.application.flow_orchestrator", "rings"),
        ("app/learning/application/x.py", "import app.learning.infra.summary_snapshot", "rings"),
        ("app/identity/application/x.py", "import app.identity.infra.repo_consent", "rings"),
        ("app/identity/domain/x.py", "import app.identity.infra.repo_consent", "rings"),
        # A lower layer's infra
        ("app/learning/application/x.py", "import app.infra.logging", "learning-lower-infra"),
        ("app/learning/infra/x.py", "import app.identity.infra.models", "learning-lower-infra"),
        ("app/identity/application/x.py", "import app.infra.persistence.db", "identity-lower-infra"),
        # Pure domain, in every domain ring
        ("app/domain/x.py", "from pydantic import BaseModel", "pure-domain"),
        ("app/domain/x.py", "import os", "pure-domain"),
        ("app/learning/domain/x.py", "from sqlalchemy import select", "pure-domain"),
        ("app/identity/domain/x.py", "import os", "pure-domain"),
        # A domain ring imports only domain rings
        ("app/learning/domain/x.py", "import app.application.ports", "domain-imports-domain"),
        ("app/learning/domain/x.py", "import app.identity.application", "domain-imports-domain"),
        ("app/identity/domain/x.py", "import app.settings", "domain-imports-domain"),
    ],
)
def test_a_forbidden_import_fails_with_its_fix(tree, rel, statement, contract):
    _plant(tree, rel, statement)
    proc = _check(tree)
    assert proc.returncode == 1
    assert "Layer model" in proc.stdout
    assert f"How to fix [{contract}]" in proc.stdout


def test_a_domain_ring_may_import_itself_and_lower_domain_rings(tree):
    _plant(tree, "app/identity/domain/a.py", "from app.domain.history import trim_history")
    _plant(tree, "app/learning/domain/a.py", "from app.identity.domain import a")
    _plant(tree, "app/learning/domain/b.py", "from app.learning.domain import a")
    proc = _check(tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_higher_layer_may_call_a_lower_one_through_its_application_ring(tree):
    _plant(tree, "app/learning/application/x.py", "import app.identity.application.consent")
    _plant(tree, "app/learning/application/y.py", "import app.application.ports")
    proc = _check(tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr


def test_a_ring_that_does_not_exist_yet_breaks_nothing(tree):
    """Identity has no domain ring yet: every contract that names one still runs and passes."""
    assert not (tree / "app/identity/domain").exists()
    proc = _check(tree)
    assert proc.returncode == 0, proc.stdout + proc.stderr


@pytest.mark.parametrize(
    "rel", ["app/courses/x.py", "app/x.py", "app/learning/x.py", "app/identity/x.py"]
)
def test_a_file_outside_the_known_folders_fails_with_its_fix(tree, rel):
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
