#!/usr/bin/env python3
"""PostToolUse(Edit|Write|MultiEdit): record which session edited which file.

The Stop gate (stop_tests.py) reads the record, to let a session go when every untested change is
another session's, and deletes it when the tests are green. One JSON line per edit,
[session_id, path from the repo root], in the git dir of the checkout that holds the file.
Appending keeps sessions that edit at the same time from overwriting each other.
"""

import json
import subprocess
import sys
from pathlib import Path

data = json.load(sys.stdin)
session = data.get("session_id")
fp = (data.get("tool_input") or {}).get("file_path")
if not session or not fp:
    sys.exit(0)
path = Path(fp).resolve()
r = subprocess.run(
    ["git", "-C", str(path.parent), "rev-parse", "--show-toplevel", "--absolute-git-dir"],
    capture_output=True,
    text=True,
)
if r.returncode != 0:
    sys.exit(0)  # not in a git checkout: no gate there either
root, git_dir = r.stdout.splitlines()
if path.is_relative_to(root):
    with (Path(git_dir) / "claude-session-edits.jsonl").open("a") as f:
        f.write(json.dumps([session, path.relative_to(root).as_posix()]) + "\n")
