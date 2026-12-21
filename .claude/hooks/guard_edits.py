#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit) guard: the deterministic CLAUDE.md rules about file content.

- The content rules in content_rules.py (sections/, layers, smooth scroll), on the file as this
  edit leaves it. guard_bash.py applies the same rules at `git commit` (issue #76).
- A prompt's `model:` change may change the provider named on the consent screen (reminder only).
"""

import json
import os
import sys
from pathlib import Path

import content_rules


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
root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or data.get("cwd") or ".").resolve()
fp = ti.get("file_path") or ""
if not fp:
    sys.exit(0)
path = Path(fp).resolve()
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

try:
    reason = content_rules.check(root, rel.as_posix(), new_text, added)
except content_rules.RulesDidNotRun as exc:
    out(context=f"The {exc.check} check didn't run on this edit ({exc}). Run `{exc.command}`.")
if reason:
    out("deny", reason)

if len(parts) == 2 and parts[0] == "prompts" and path.suffix == ".md" and "model:" in added:
    out(
        context="Reminder: if this `model:` change moves the prompt to a provider not already "
        "named on the consent screen, update the 'Your messages are sent to …' sentence in "
        "frontend/components/ConsentScreen.tsx and docs/features.md in the same change."
    )

sys.exit(0)
