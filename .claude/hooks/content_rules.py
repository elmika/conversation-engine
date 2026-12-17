"""The content rules both guards apply, so they can't drift apart (issue #76).

guard_edits.py applies them to each Edit/Write (the file as the edit leaves it) and guard_bash.py
to each `git commit` (the files as they would be committed), so a file written by any route (the
shell, `ruff --fix`, `git mv` plus a rewrite, the ruff PostToolUse hook) is checked before it lands.

- `sections/` is runtime-only learner state (gitignored, lives on the volume): never hand-write it.
- Layer rules: the contracts in pyproject.toml, through scripts/check_layers.py, so the hooks and
  `make check-layers` can't drift apart.
- Streaming scroll rule: never `behavior: "smooth"` in the frontend (checked on added text only).
"""

import re
import sys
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
    """The layer check crashed or couldn't load: the caller lets the change through and says so."""


def check(root: Path, rel: str, text: str, added: str) -> str | None:
    """The reason `rel` (repo-relative, posix) breaks a rule, or None.

    `text` is the whole file as it would be; `added` is only what this change adds (the smooth
    rule looks at that, so an existing line doesn't block an unrelated change). `root` is where
    pyproject.toml and scripts/check_layers.py live.
    """
    path = PurePosixPath(rel)
    top = path.parts[0] if path.parts else ""
    if top == "sections":
        return SECTIONS
    if top == "app" and path.suffix == ".py":
        return _layers(root, rel, text)
    if top == "frontend" and path.suffix in (".ts", ".tsx") and SMOOTH.search(added):
        return SMOOTH_REASON
    return None


def _layers(root: Path, rel: str, text: str) -> str | None:
    try:
        scripts = str(root / "scripts")
        if scripts not in sys.path:
            sys.path.insert(0, scripts)
        import check_layers

        bad = check_layers.bad_imports(rel, text, check_layers.load_contracts(root))
        if not bad:
            return None
        lines = ", ".join(f"line {n}: {m}" for n, m, _ in bad)
        broken = list(dict.fromkeys(contract for _, _, contract in bad))
        return f"Layer rule: {rel} ({lines}).\n\n{check_layers.fix_message(broken)}"
    except Exception as exc:
        raise RulesDidNotRun(f"{type(exc).__name__}: {exc}") from exc
