#!/usr/bin/env python3
"""PreToolUse(Edit|Write|MultiEdit) guard: the deterministic CLAUDE.md rules about file content.

- `sections/` is runtime-only learner state (gitignored, lives on the volume): never hand-write it.
- Layer rule: a lower layer never imports a higher one. Reuses tests/test_architecture.py's own
  layer map, so the hook and the test can't drift apart.
- Streaming scroll rule: never `behavior: "smooth"` in the frontend.
- A prompt's `model:` change may change the provider named on the consent screen (reminder only).
"""

import json
import os
import sys
import tempfile
import types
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
    sys.modules.setdefault("pytest", types.ModuleType("pytest"))  # the test module imports it
    sys.path.insert(0, str(root / "tests"))
    try:
        import test_architecture as arch  # noqa: E402
    except Exception:
        arch = None
    if arch is not None:
        layer = arch._file_layer(root / rel)  # _file_layer resolves against APP = <root>/app
        if layer and layer != "API":
            with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False) as f:
                f.write(new_text)
            try:
                imports = arch._app_imports(Path(f.name))
            finally:
                os.unlink(f.name)
            bad = [
                (n, m)
                for n, m in imports
                if (ml := arch._module_layer(m)) and ml not in arch.ALLOWED[layer]
            ]
            if bad:
                lines = ", ".join(f"line {n}: {m}" for n, m in bad)
                out(
                    "deny",
                    f"Layer rule: {rel} is {layer} and may not import a higher layer ({lines}). "
                    "Reach upward through a port in app/application/ports.py instead.",
                )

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
