"""The content rules both guards apply, so they can't drift apart (issue #76).

guard_edits.py applies them to each Edit/Write (the file as the edit leaves it) and guard_bash.py
to each `git commit` (the files as they would be committed), so a file written by any route (the
shell, `ruff --fix`, `git mv` plus a rewrite, the ruff PostToolUse hook) is checked before it lands.

- `sections/` is runtime-only learner state (gitignored, lives on the volume): never hand-write it.
- Layer rules: the contracts in pyproject.toml, through layer_rules.py (beside this file), which
  `make check-layers` also uses, so the hooks and the check can't drift apart.
- Streaming scroll rule: never `behavior: "smooth"` in the frontend (checked on added text only).
- Frontend rules: no API client import or `fetch(` in a component, and the file-length limit,
  through frontend_rules.py (beside this file), which reads the same exemptions ESLint does.
"""

import re
from pathlib import Path, PurePosixPath

SECTIONS = (
    "`sections/` is runtime-only learner state (gitignored, populated on the volume). "
    "A file that's the same for every learner belongs in `prompts/`, seeded into the DB."
)

SMOOTH = re.compile(r"""behavior\s*:\s*["']smooth["']""")
SMOOTH_REASON = (
    'Streaming scroll rule: use `behavior: "auto"`, never "smooth" — smooth animations '
    "restart on every chunk and fight the reader's scroll. "
    "See the frontend-conventions skill."
)


RULED = ("sections", "app", "frontend")


def applies_to(rel: str) -> bool:
    """False for files no rule here looks at: the commit check skips reading them."""
    return PurePosixPath(rel).parts[:1] in [(top,) for top in RULED]


class RulesDidNotRun(Exception):
    """A check crashed or couldn't load: the caller lets the change through and says so.

    `check` names it and `command` is what the user runs instead, for the caller's message.
    """

    def __init__(self, detail: str, check: str = "layer", command: str = "make check-layers"):
        super().__init__(detail)
        self.check = check
        self.command = command


def check(root: Path, rel: str, text: str, added: str) -> str | None:
    """The reason `rel` (repo-relative, posix) breaks a rule, or None.

    `text` is the whole file as it would be; `added` is only what this change adds (the smooth
    rule looks at that, so an existing line doesn't block an unrelated change). `root` is where
    pyproject.toml (the layer contracts) lives.
    """
    path = PurePosixPath(rel)
    top = path.parts[0] if path.parts else ""
    if top == "sections":
        return SECTIONS
    if top == "app" and path.suffix == ".py":
        return _layers(root, rel, text)
    if top == "frontend" and path.suffix in (".ts", ".tsx"):
        if SMOOTH.search(added):
            return SMOOTH_REASON
        return _frontend(root, rel, text)
    return None


def _frontend(root: Path, rel: str, text: str) -> str | None:
    try:
        import frontend_rules  # this hook's own directory, never an agent-editable file

        return frontend_rules.check(root, rel, text)
    except Exception as exc:
        raise RulesDidNotRun(f"{type(exc).__name__}: {exc}", "frontend", "make lint") from exc


def _layers(root: Path, rel: str, text: str) -> str | None:
    try:
        import layer_rules  # this hook's own directory, never an agent-editable file

        bad = layer_rules.bad_imports(rel, text, layer_rules.load_contracts(root))
        if not bad:
            return None
        lines = ", ".join(f"line {n}: {m}" for n, m, _ in bad)
        broken = list(dict.fromkeys(contract for _, _, contract in bad))
        return f"Layer rule: {rel} ({lines}).\n\n{layer_rules.fix_message(broken)}"
    except Exception as exc:
        raise RulesDidNotRun(f"{type(exc).__name__}: {exc}") from exc
