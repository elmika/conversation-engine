#!/usr/bin/env python3
"""Stop hook: a turn can't end while the tests are red (B5, issue #88).

- Runs tests only when the working tree (tracked plus untracked, non-ignored files) differs from
  the last tree tested. The fingerprint is a git tree hash, and a green result is cached per tree,
  so a read-only turn, or one that changed nothing since a green run, costs nothing.
- A red result on an unchanged tree may be a flake (#135), so each further stop reruns the failing
  targets while fewer than 3 blocks are used. A tree that stays red costs up to 3 runs; after that
  its last result is reused.
- Scoped: a change only under frontend/ runs `make test-frontend`. Any other change runs
  `make test-backend` (docs/ too: the doc-reference check runs there). A target that failed last
  time is rerun until it passes.
- Red: block, with the failure tail as the reason. Loop guard: after 3 blocks the turn ends with a
  systemMessage saying it ended red. The blocks count against the working tree, not the turn (#98):
  a new turn gets its tries back only if the tree has changed since the last red stop. Until then
  each turn ends with one message and no block, so a tree that is red on purpose costs one line.
  Within a turn the count goes on even when the tree changes, or failed fixes could loop forever:
  stop_hook_active stays true for the rest of the turn, also after tool calls (seen live, B5 part
  1b). Green resets it.
- Sessions that share a checkout: a session ends its turn without tests when every file changed
  since the last green run was edited by another session and none by this one (record_edit.py keeps
  the record). This saves time, it guarantees nothing. Only the edit tools are recorded, so another
  session's shell changes still block whoever stops, and so does any file nobody is recorded for.
  Without a readable record or a green run to compare with, the gate runs as usual.
- Every systemMessage (ended red, skipped, timeout) is also written to the log line as
  `message="…"`, because only the user sees it.
- If Docker isn't running, the gate can't run: the turn ends, with a systemMessage saying so.

State and log live in `git rev-parse --absolute-git-dir` (never tracked; a worktree gets its own).
Tests replace the command with STOP_GATE_CMD (run by sh, target in $STOP_GATE_TARGET).
"""

import datetime
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

MAX_BLOCKS = 3
TAIL_LINES = 40
RUN_TIMEOUT = 280  # seconds; the hook's own timeout in settings.json is 300
EMPTY_TREE = "4b825dc642cb6eb9a060e54bf8d69288fbee4904"


def git(root: str, *args: str, env: dict | None = None) -> str:
    r = subprocess.run(["git", "-C", root, *args], capture_output=True, text=True, env=env)
    return r.stdout.strip() if r.returncode == 0 else ""


def tree_of_worktree(root: str, git_dir: Path) -> str:
    """Tree hash of the working tree as `git add -A` would stage it, without touching the index."""
    with tempfile.TemporaryDirectory() as tmp:
        index = Path(tmp) / "index"
        if (git_dir / "index").exists():
            shutil.copy(git_dir / "index", index)  # reuses stat info: no full rehash
        env = {**os.environ, "GIT_INDEX_FILE": str(index)}
        git(root, "add", "-A", env=env)
        return git(root, "write-tree", env=env)


def targets_for(paths: list[str]) -> set[str]:
    return {"test-frontend" if p.startswith("frontend/") else "test-backend" for p in paths}


def emit(payload: dict) -> None:
    if payload:
        print(json.dumps(payload))
    sys.exit(0)


data = json.load(sys.stdin)
cwd = data.get("cwd") or os.environ.get("CLAUDE_PROJECT_DIR") or "."
root = git(cwd, "rev-parse", "--show-toplevel")
if not root:
    sys.exit(0)  # not a git checkout: nothing to gate
git_dir = Path(git(root, "rev-parse", "--absolute-git-dir"))
state_path = git_dir / "claude-stop-gate.json"
log_path = git_dir / "claude-stop-gate.log"
edits_path = git_dir / "claude-session-edits.jsonl"

try:
    state = json.loads(state_path.read_text())
except (OSError, ValueError):
    state = {}
new_turn = not data.get("stop_hook_active")

tree = tree_of_worktree(root, git_dir)
if new_turn and tree != state.get("red_tree"):
    state["blocks"] = 0  # changed since the last red stop: a full set of tries
base = state.get("tree") or git(root, "rev-parse", "HEAD^{tree}") or EMPTY_TREE
failing = set(state.get("failing", []))


def log(targets: set[str], result: str, decision: str, seconds: float, message: str = "") -> None:
    stamp = datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds")
    line = f"{stamp} tree={tree[:12]} targets={','.join(sorted(targets)) or '-'} "
    line += f"result={result} decision={decision} seconds={seconds:.1f}"
    line += f" message={json.dumps(message)}\n" if message else "\n"
    with log_path.open("a") as f:
        f.write(line)


def end_turn(targets: set[str], result: str, decision: str, seconds: float, message: str) -> None:
    """Let the turn end with a systemMessage. Only the user sees it, so the log keeps a copy."""
    log(targets, result, decision, seconds, message)
    emit({"systemMessage": message})


def save() -> None:
    state_path.write_text(json.dumps(state))


def only_others_edits() -> bool:
    """Every file changed since the last green run was edited by another session, none by this."""
    session, green = data.get("session_id"), state.get("green_tree")
    if not session or not green:
        return False
    editors: dict[str, set[str]] = {}
    try:
        for line in edits_path.read_text().splitlines():
            editor, path = json.loads(line)
            editors.setdefault(path, set()).add(editor)
    except (OSError, ValueError, TypeError):
        return False
    changed = git(root, "diff-tree", "-r", "--name-only", green, tree).splitlines()
    return bool(changed) and all(p in editors and session not in editors[p] for p in changed)


if only_others_edits():
    message = "Stop gate didn't run: the only untested changes are another session's edits."
    end_turn(set(), "skipped", "allow", 0, message)

if tree == state.get("tree"):
    # Unchanged: a green result stands. A red one may be a flake, so rerun it while tries are left.
    targets: set[str] = failing if state.get("blocks", 0) < MAX_BLOCKS else set()
else:
    changed = git(root, "diff-tree", "-r", "--name-only", base, tree).splitlines()
    targets = targets_for(changed) | failing

started = time.monotonic()
output = state.get("output", "")
if targets:
    cmd = os.environ.get("STOP_GATE_CMD")
    if cmd is None:
        if subprocess.run(["docker", "info"], capture_output=True).returncode != 0:
            end_turn(targets, "skipped", "allow", 0, "Stop gate didn't run: Docker isn't running.")
        cmd = 'make "$STOP_GATE_TARGET"'
    failing, outputs = set(), []
    for target in sorted(targets):
        try:
            r = subprocess.run(
                ["sh", "-c", cmd],
                cwd=root,
                env={**os.environ, "STOP_GATE_TARGET": target},
                capture_output=True,
                text=True,
                timeout=RUN_TIMEOUT,
            )
        except subprocess.TimeoutExpired:
            end_turn(
                targets,
                "timeout",
                "allow",
                time.monotonic() - started,
                f"Stop gate didn't finish: make {target} took over {RUN_TIMEOUT}s, so the tests "
                "weren't checked.",
            )
        if r.returncode != 0:
            failing.add(target)
            tail = "\n".join((r.stdout + r.stderr).splitlines()[-TAIL_LINES:])
            outputs.append(f"$ make {target}\n{tail}")
    output = "\n\n".join(outputs)
    state.update(tree=tree, failing=sorted(failing), output=output)
seconds = time.monotonic() - started
checked = targets or set(state.get("failing", []))

if not failing:
    state.update(tree=tree, green_tree=tree, blocks=0)
    save()
    edits_path.unlink(missing_ok=True)  # tested: later changes need a new record
    log(checked, "pass", "allow", seconds)
    sys.exit(0)

names = ", ".join(f"make {t}" for t in sorted(failing))
state["red_tree"] = tree
if state.get("blocks", 0) >= MAX_BLOCKS:
    save()
    message = f"{names} still failing after {MAX_BLOCKS} attempts; turn ended red."
    if new_turn:
        message += " Nothing changed since, so no new attempts until a file does."
    end_turn(checked, "fail", "allow-red", seconds, message)

state["blocks"] = state.get("blocks", 0) + 1
save()
log(checked, "fail", "block", seconds)
emit(
    {
        "decision": "block",
        "reason": f"Stop gate: {names} failed. Fix the failures before ending the turn, or say "
        f"plainly that they're still failing (attempt {state['blocks']} of {MAX_BLOCKS}).\n\n"
        f"{output}",
    }
)
