"""Fix-it hints for ruff's size limits: what shape to move to, not just that a limit was crossed.

Used by ruff_edited.py (PostToolUse), which shows them on the block, and by scripts/lint.py
(`make lint`, CI). It lives in .claude/hooks/ so a hook never executes a file the agent can edit.
"""

import re

NO_NOQA = (
    "Don't add a `# noqa`: an exception needs an issue and the user's sign-off, like the existing "
    "ones (`# noqa: <RULE>  # #<issue>`)."
)

HINTS = {
    "C901": (
        "C901 (complexity over 10): split the function into one small function per case or "
        "branch, or replace an if/elif chain with a dict lookup. " + NO_NOQA
    ),
    "PLR0913": (
        "PLR0913 (more than 5 arguments): if the values travel together, group them in a "
        "dataclass (a parameter object) and pass that. If they don't, the function or class is "
        "doing more than one job: split it. " + NO_NOQA
    ),
    "PLR0915": (
        "PLR0915 (more than 50 statements): extract each step into a named helper function, so "
        "this one reads as a short list of steps. " + NO_NOQA
    ),
}
CODE = re.compile(r"\b(C901|PLR0913|PLR0915)\b")


def hints_for(ruff_output: str) -> list[str]:
    """The fix-it hint for each size limit named in ruff's output, once per rule."""
    codes = {m.group(1) for m in CODE.finditer(ruff_output)}
    return [HINTS[c] for c in sorted(codes)]
