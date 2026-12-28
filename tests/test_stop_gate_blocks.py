"""The Stop gate counts its blocks per working tree, not per turn (#98).

A tree that is red on purpose (docs/agents/planted-gate.md) used to cost three blocks every turn.
The rest of the gate is tested in test_claude_hooks.py, which is at its line ceiling (#91).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOK = ROOT / ".claude" / "hooks" / "stop_tests.py"

pytestmark = pytest.mark.skipif(not HOOK.is_file(), reason=".claude/hooks not in this checkout")


class Gate:
    """The Stop hook on a throwaway repo; its test command fails while `red` is True."""

    def __init__(self, folder: Path) -> None:
        self.repo, self._flag, self._runs = folder / "repo", folder / "fail", folder / "runs"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)

    def write(self, text: str) -> None:
        (self.repo / "a.py").write_text(text)

    def stop(self, *, red: bool, new_turn: bool) -> dict:
        self._flag.write_text("1" if red else "0")
        cmd = (
            f'echo run >> "{self._runs}"; echo "output of run $(grep -c run "{self._runs}")"; '
            f'exit "$(cat "{self._flag}")"'
        )
        proc = subprocess.run(
            [sys.executable, str(HOOK)],
            input=json.dumps({"cwd": str(self.repo), "stop_hook_active": not new_turn}),
            capture_output=True,
            text=True,
            env={**os.environ, "STOP_GATE_CMD": cmd},
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def turn(self, *, red: bool = True) -> list[dict]:
        """One turn that stops again after each block, until the gate lets it end."""
        outs = [self.stop(red=red, new_turn=True)]
        while outs[-1].get("decision") == "block":
            assert len(outs) < 10, "the gate never lets the turn end"
            outs.append(self.stop(red=red, new_turn=False))
        return outs

    def runs(self) -> int:
        return len(self._runs.read_text().split()) if self._runs.exists() else 0


@pytest.fixture
def gate(tmp_path):
    return Gate(tmp_path)


def _blocks(outs: list[dict]) -> int:
    return sum(out.get("decision") == "block" for out in outs)


def test_a_known_red_tree_costs_one_message_per_turn(gate):
    gate.write("x")
    assert _blocks(gate.turn()) == 3
    for _ in range(2):
        outs = gate.turn()
        assert len(outs) == 1
        assert "decision" not in outs[0]
        assert "make test-backend still failing" in outs[0]["systemMessage"]
        assert "no new attempts until a file does" in outs[0]["systemMessage"]
    assert gate.runs() == 3  # one per block in the first turn; the later turns add none


def test_a_flaky_red_is_rerun_on_an_unchanged_tree(gate):
    gate.write("x")
    assert gate.stop(red=True, new_turn=True)["decision"] == "block"
    assert gate.stop(red=False, new_turn=False) == {}
    assert gate.runs() == 2


def test_a_rerun_that_stays_red_reports_its_own_output(gate):
    gate.write("x")
    assert "output of run 1" in gate.stop(red=True, new_turn=True)["reason"]
    reason = gate.stop(red=True, new_turn=False)["reason"]
    assert "output of run 2" in reason
    assert "output of run 1" not in reason


def test_a_changed_tree_gets_three_blocks_again(gate):
    gate.write("x")
    gate.turn()
    gate.write("y")
    assert _blocks(gate.turn()) == 3


def test_blocks_left_over_from_an_interrupted_turn_still_count(gate):
    gate.write("x")
    assert gate.stop(red=True, new_turn=True)["decision"] == "block"  # then the user interrupts
    assert _blocks(gate.turn()) == 2


def test_changing_the_tree_within_a_turn_gives_no_extra_tries(gate):
    blocks = 0
    for i in range(5):
        gate.write(f"fix {i}")
        blocks += _blocks([gate.stop(red=True, new_turn=i == 0)])
    assert blocks == 3


def test_green_resets_the_count(gate):
    gate.write("x")
    gate.turn()
    gate.write("y")
    assert gate.turn(red=False) == [{}]
    gate.write("x")  # back to the tree that had used up its tries
    assert _blocks(gate.turn()) == 3
