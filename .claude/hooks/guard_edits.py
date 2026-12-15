#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit) guard: the deterministic CLAUDE.md rules about file content.

- `sections/` is runtime-only learner state (gitignored, lives on the volume): never hand-write it.
- Layer rules: the contracts in pyproject.toml, through scripts/check_layers.py, so the hook and
  `make check-layers` can't drift apart.
- Streaming scroll rule: never `behavior: "smooth"` in the frontend.
- A prompt's `model:` change may change the provider named on the consent screen (reminder only).
"""

import json
import os
import sys
from pathlib import Path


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

if parts and parts[0] == "sections":
    out(
        "deny",
        "`sections/` is runtime-only learner state (gitignored, populated on the volume). "
        "A file that's the same for every learner belongs in `prompts/`, seeded into the DB.",
    )

if parts and parts[0] == "app" and path.suffix == ".py":
    sys.path.insert(0, str(root / "scripts"))
    try:
        import check_layers

        bad = check_layers.bad_imports(rel.as_posix(), new_text, check_layers.load_contracts(root))
        if bad:
            lines = ", ".join(f"line {n}: {m}" for n, m, _ in bad)
            broken = list(dict.fromkeys(contract for _, _, contract in bad))
            reason = f"Layer rule: {rel} ({lines}).\n\n{check_layers.fix_message(broken)}"
    except Exception as exc:
        out(
            context=f"The layer check didn't run on this edit ({type(exc).__name__}: {exc}). "
            "Run `make check-layers`."
        )
    if bad:
        out("deny", reason)

if parts and parts[0] == "frontend" and path.suffix in (".ts", ".tsx"):
    import re

    if re.search(r"""behavior\s*:\s*["']smooth["']""", added):
        out(
            "deny",
            'Streaming scroll rule: use `behavior: "auto"`, never "smooth" — smooth animations '
            "restart on every chunk and fight the reader's scroll. "
            "See the frontend-conventions skill.",
        )

if len(parts) == 2 and parts[0] == "prompts" and path.suffix == ".md" and "model:" in added:
    out(
        context="Reminder: if this `model:` change moves the prompt to a provider not already "
        "named on the consent screen, update the 'Your messages are sent to …' sentence in "
        "frontend/components/ConsentScreen.tsx and docs/features.md in the same change."
    )

sys.exit(0)
