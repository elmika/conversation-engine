"""No undefined name (F821) is left in the repo's Python.

The edit hook (.claude/hooks/ruff_edited.py) only reports one, because it's usually a half-done
edit. One that stays in code no test runs would pass pytest, and so the Stop gate, which runs
`make test-backend`. This test is what makes the gate catch it. CI also runs all of ruff.
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def _undefined_names(folder: Path) -> str:
    cmd = [sys.executable, "-m", "ruff", "check", "--no-cache", "--select", "F821"]
    proc = subprocess.run(
        [*cmd, "--output-format", "concise", "."], cwd=folder, capture_output=True, text=True
    )
    assert proc.returncode in (0, 1), proc.stderr  # 2: ruff itself failed
    return proc.stdout if proc.returncode else ""


def test_an_undefined_name_in_code_nothing_runs_is_found(tmp_path):
    (tmp_path / "a.py").write_text("def never_called():\n    return no_such_name\n")
    assert "a.py:2:12: F821" in _undefined_names(tmp_path)


def test_the_repo_has_no_undefined_names():
    assert _undefined_names(ROOT) == ""
