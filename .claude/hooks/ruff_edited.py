#!/usr/bin/env python3
"""PostToolUse(Edit|Write|MultiEdit): ruff on the Python file just edited (B5, issue #88).

- `ruff format` is applied to the file: it's deterministic, and CI's `ruff format --check` wants it.
- `ruff check` runs without --fix. An autofix mid-way through a multi-edit change can delete an
  import the next edit needs.
- F401/F841 (unused import or variable), F821 (undefined name) and E501 (line too long) are
  reported as context only, because they're often transient until the next edit: the import or the
  definition comes next. CI catches every real leftover, and the Stop gate an undefined name
  (tests/test_undefined_names.py).
  Any other violation blocks, which sends it back to the agent.

Ruff is the venv's `ruff` when it's on PATH (image, CI), else `uvx ruff@<uv.lock version>`
(the host, like scripts/git-hooks/pre-push).
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NoReturn

SOFT = {"F401", "F821", "F841", "E501"}


def out(payload: dict) -> NoReturn:
    print(json.dumps(payload))
    sys.exit(0)


def context(text: str) -> NoReturn:
    out({"hookSpecificOutput": {"hookEventName": "PostToolUse", "additionalContext": text}})


def ruff_cmd(root: Path) -> list[str] | None:
    if shutil.which("ruff"):
        return ["ruff"]
    if not shutil.which("uvx"):
        return None
    m = re.search(r'^name = "ruff"\nversion = "([^"]+)"', _read(root / "uv.lock"), re.M)
    return ["uvx", "--quiet", f"ruff@{m.group(1) if m else 'latest'}"]


def _read(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8")
    except OSError:
        return ""


data = json.load(sys.stdin)
root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".").resolve()
fp = (data.get("tool_input") or {}).get("file_path") or ""
path = Path(fp).resolve() if fp else None
if path is None or path.suffix != ".py" or not path.is_file():
    sys.exit(0)
try:
    path.relative_to(root)
except ValueError:
    sys.exit(0)  # outside the repo: not our business

found = ruff_cmd(root)
if found is None:
    context("ruff didn't run on this edit (no ruff or uvx on PATH). Run `make lint`.")
ruff: list[str] = found


def run(*args: str) -> subprocess.CompletedProcess:
    return subprocess.run([*ruff, *args], cwd=root, capture_output=True, text=True, timeout=25)


run("format", "--force-exclude", "--quiet", str(path))
r = run("check", "--force-exclude", "--no-fix", "--output-format", "concise", str(path))
if r.returncode == 0:
    sys.exit(0)
CODE = re.compile(r":\d+:\d+: ([A-Z]+\d+)")
lines = [ln for ln in r.stdout.splitlines() if CODE.search(ln)]
if not lines:
    context(f"ruff check didn't run cleanly on {path.name}:\n{(r.stdout + r.stderr).strip()}")
soft = [ln for ln in lines if (m := CODE.search(ln)) and m.group(1) in SOFT]
if len(soft) < len(lines):
    reason = "ruff check on the file you just edited:\n" + "\n".join(lines)
    try:  # the size-limit fix-it hints (shared with `make lint` and CI); never at the block's cost
        from lint_hints import hints_for  # this hook's own directory, never an agent-editable file

        reason += "".join(f"\n- {h}" for h in hints_for(r.stdout))
    except Exception:
        pass
    out({"decision": "block", "reason": reason})
context(
    "ruff (context only, may resolve with your next edit; `make lint` and CI fail on it):\n"
    + "\n".join(soft)
)
