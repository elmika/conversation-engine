#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit) guard: the deterministic CLAUDE.md rules about file content.

- The content rules in content_rules.py (sections/, layers, smooth scroll), on the file as this
  edit leaves it. guard_bash.py applies the same rules at `git commit` (issue #76).
- An edit to a test that is already in HEAD asks the user first (issue #127): Tier 1 in CLAUDE.md.
  Every edit asks, not only removals. A broken content rule is still denied, without asking.
- A prompt's `model:` change may change the provider named on the consent screen (reminder only).
"""

import json
import os
import subprocess
import sys
from pathlib import Path

import content_rules
from disk_path import on_disk

TEST_DIRS = ("tests/", "frontend/tests/", "frontend/e2e/")
TEST_SUFFIXES = (".test.ts", ".test.tsx")


def is_test_path(rel: str) -> bool:
    """A test, or a helper in a test folder: a fixture can weaken a test as well as the test can."""
    return rel.startswith(TEST_DIRS) or rel.endswith(TEST_SUFFIXES)


def in_head(root: Path, rel: str) -> bool | None:
    """Whether `rel` is in the last commit; None when git can't say."""
    try:
        proc = subprocess.run(
            ["git", "-C", str(root), "ls-tree", "--name-only", "HEAD", "--", rel],
            capture_output=True,
            timeout=5,  # the hook itself has 10 s
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    return bool(proc.stdout.strip()) if proc.returncode == 0 else None


def existing_test_reason(root: Path, rel: str) -> str:
    """Why this edit needs the user's answer, or "" when it doesn't."""
    if not is_test_path(rel):
        return ""
    known = in_head(root, rel)
    if known is False or (known is None and not (root / rel).exists()):
        return ""
    unread = " (HEAD couldn't be read, so any test file on disk counts.)" if known is None else ""
    return (
        f"Tier 1: {rel} is an existing test. Is the test wrong, or the app? The user decides. "
        f"A new test file needs no approval.{unread}"
    )


def out(decision: str | None = None, reason: str = "", context: str = "") -> None:
    hso: dict = {"hookEventName": "PreToolUse"}
    if decision:
        hso["permissionDecision"] = decision
        hso["permissionDecisionReason"] = reason
    if context:
        hso["additionalContext"] = context
    print(json.dumps({"hookSpecificOutput": hso}))
    sys.exit(0)


data = json.load(sys.stdin)
ti = data.get("tool_input", {})
root = on_disk(Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".").resolve())
fp = ti.get("file_path") or ""
if not fp:
    sys.exit(0)
path = on_disk(Path(fp).resolve())  # before any rule: they all compare the path as text
try:
    rel = path.relative_to(root)
except ValueError:
    sys.exit(0)  # outside the repo: not our business

# Resulting file content after this tool call.
if "content" in ti:
    new_text = ti["content"]
    added = new_text
else:
    try:
        new_text = path.read_text(encoding="utf-8")
    except OSError:
        new_text = ""
    edits = ti.get("edits") or [ti]
    added = ""
    for e in edits:
        old, new = e.get("old_string", ""), e.get("new_string", "")
        added += new + "\n"
        if old:
            new_text = (
                new_text.replace(old, new)
                if e.get("replace_all")
                else new_text.replace(old, new, 1)
            )

parts = rel.parts

reason, not_run = None, ""
try:
    reason = content_rules.check(root, rel.as_posix(), new_text, added)
except content_rules.RulesDidNotRun as exc:
    not_run = f"The {exc.check} check didn't run on this edit ({exc}). Run `{exc.command}`."
if reason:
    out("deny", reason)

ask = existing_test_reason(root, rel.as_posix())
if ask or not_run:
    out("ask" if ask else None, ask, not_run)

if len(parts) == 2 and parts[0] == "prompts" and path.suffix == ".md" and "model:" in added:
    out(
        context="Reminder: if this `model:` change moves the prompt to a provider not already "
        "named on the consent screen, update the 'Your messages are sent to …' sentence in "
        "frontend/components/ConsentScreen.tsx and docs/features.md in the same change."
    )

sys.exit(0)
