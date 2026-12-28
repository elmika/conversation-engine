"""The Stop gate lets a session go when the only untested changes are another session's edits.

Runs the two hooks together: record_edit.py writes the record, stop_tests.py reads it.
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / ".claude" / "hooks"

pytestmark = pytest.mark.skipif(
    not (HOOKS / "stop_tests.py").is_file(), reason=".claude/hooks not in this checkout"
)


class Checkout:
    """A throwaway repo, green at the start, that the sessions `me` and `other` share."""

    def __init__(self, folder: Path) -> None:
        self.repo = folder
        self.record = folder / ".git" / "claude-session-edits.jsonl"
        subprocess.run(["git", "init", "-q", str(folder)], check=True)
        self.shell_write("start.py")
        assert self.stop("me", red=False) == {}

    def _hook(self, name: str, payload: dict, **env: str) -> dict:
        proc = subprocess.run(
            [sys.executable, str(HOOKS / name)],
            input=json.dumps({"cwd": str(self.repo), **payload}),
            capture_output=True,
            text=True,
            env={**os.environ, **env},
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def shell_write(self, name: str, text: str = "x") -> None:
        (self.repo / name).write_text(text)

    def edit(self, session: str, name: str, text: str = "x") -> None:
        self.shell_write(name, text)
        tool_input = {"file_path": str(self.repo / name)}
        self._hook("record_edit.py", {"session_id": session, "tool_input": tool_input})

    def stop(self, session: str, *, red: bool = True) -> dict:
        cmd = "exit 1" if red else "exit 0"
        return self._hook("stop_tests.py", {"session_id": session}, STOP_GATE_CMD=cmd)


@pytest.fixture
def checkout(tmp_path):
    return Checkout(tmp_path)


def _blocked(out: dict) -> bool:
    return out.get("decision") == "block"


def test_only_another_sessions_edits_let_me_go(checkout):
    checkout.edit("other", "a.py")
    out = checkout.stop("me")
    assert not _blocked(out)
    assert "another session's edits" in out["systemMessage"]
    assert _blocked(checkout.stop("other"))  # the one who made the edit is still held
    assert not _blocked(checkout.stop("me"))  # also once the tree is known to be red


def test_my_own_edits_block(checkout):
    checkout.edit("me", "a.py")
    assert _blocked(checkout.stop("me"))


@pytest.mark.parametrize("mine", ["a.py", "b.py"], ids=["same file", "another file"])
def test_a_mix_blocks(checkout, mine):
    checkout.edit("other", "a.py")
    checkout.edit("me", mine, "y")
    assert _blocked(checkout.stop("me"))


def test_a_change_nobody_is_recorded_for_blocks(checkout):
    checkout.edit("other", "a.py")
    checkout.shell_write("b.py")
    assert _blocked(checkout.stop("me"))


def test_a_record_from_before_the_last_green_run_does_not_count(checkout):
    checkout.edit("other", "a.py")
    assert checkout.stop("other", red=False) == {}
    checkout.shell_write("a.py", "changed from a shell")
    assert _blocked(checkout.stop("me"))


@pytest.mark.parametrize("record", [None, "not json\n", "[1]\n"])
def test_without_a_readable_record_the_gate_runs(checkout, record):
    checkout.edit("other", "a.py")
    if record is None:
        checkout.record.unlink()
    else:
        checkout.record.write_text(record)
    assert _blocked(checkout.stop("me"))
