"""scripts/git-hooks/pre-push: every check runs, every failure is reported, and a push of a commit
other than HEAD is flagged. (The hook's pass on the real tree is in test_claude_hooks.py.)"""

import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / "scripts" / "git-hooks" / "pre-push"
FAIL = "import sys\nprint('{name} failed')\nsys.exit(1)\n"

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")


def _git(repo: Path, *args: str) -> str:
    cmd = ["git", "-c", "user.name=t", "-c", "user.email=t@t", *args]
    return subprocess.run(cmd, cwd=repo, check=True, capture_output=True, text=True).stdout.strip()


@pytest.fixture
def repo(tmp_path: Path) -> Path:
    """A repo whose checks all fail: the two Python scripts and a stub uvx for ruff."""
    (tmp_path / "scripts").mkdir()
    for script in ("check_doc_refs", "lint"):
        (tmp_path / "scripts" / f"{script}.py").write_text(FAIL.format(name=script))
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "commit", "-qm", "init")
    return tmp_path


def _run(repo: Path, stdin: str = "") -> subprocess.CompletedProcess:
    bin_dir = repo.parent / "bin"
    bin_dir.mkdir(exist_ok=True)
    uvx = bin_dir / "uvx"
    uvx.write_text('#!/bin/sh\necho "ruff $*"\nexit 1\n')
    uvx.chmod(0o755)
    py = bin_dir / "python3"
    if not py.exists():
        py.symlink_to(sys.executable)
    env = {**os.environ, "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
    return subprocess.run(
        ["sh", str(HOOK)], input=stdin, capture_output=True, text=True, cwd=repo, env=env
    )


def test_every_check_runs_and_every_failure_is_reported(repo):
    proc = _run(repo)
    assert proc.returncode == 1
    for name in ("check_doc_refs failed", "lint failed", " check .", " format --check ."):
        assert name in proc.stdout
    assert "failed: doc-reference file-length ruff-check ruff-format" in proc.stderr


def test_pushing_a_commit_other_than_head_is_flagged(repo):
    head = _git(repo, "rev-parse", "HEAD")
    other = "1" * 40
    proc = _run(repo, f"refs/heads/x {other} refs/heads/x {'0' * 40}\n")
    assert f"pushing refs/heads/x ({other}), but HEAD is {head}" in proc.stderr


def test_pushing_head_is_not_flagged(repo):
    head = _git(repo, "rev-parse", "HEAD")
    proc = _run(repo, f"refs/heads/x {head} refs/heads/x {'0' * 40}\n")
    assert "warning" not in proc.stderr
