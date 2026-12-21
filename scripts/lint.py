"""`make lint` and CI: ruff, a fix-it hint for each size limit it reports, then file length.

Ruff's messages for its size limits only say a limit was crossed. The hints say what shape to
move to. They live in `.claude/hooks/lint_hints.py`, which the PostToolUse hook `ruff_edited.py`
also uses, so an agent sees the same hint the moment it edits a file over a limit. The table sits
with the hooks, not here, because a hook must never execute a file the agent can edit.

Ruff has no file-length rule, so this checks it: a tracked .py file may have at most
`max-lines` lines ([tool.lint-limits] in pyproject.toml), and a tracked frontend .ts/.tsx file at
most `frontend-max-lines` (one ratchet for both, rather than a second exemption list in ESLint).
A file that was already over the limit when it came in has a ceiling, its length at the time plus
the issue that will split it. It may not grow past its ceiling, and when it shrinks, the ceiling
must come down with it (a ratchet).

Ruff runs on the whole tree. The length check reads the files git tracks; `make lint` also gives it
the new ones git doesn't ignore, so a file is checked before its first commit.

Usage: python scripts/lint.py                     (CI, where git is available)
       <list of files> | python scripts/lint.py --tracked-stdin   (`make lint`: the host lists)
       python3 scripts/lint.py --length-only      (the pre-push hook, which runs ruff itself)
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
CONFIG_TABLE = "[tool.lint-limits.ceilings] in pyproject.toml"

sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
from lint_hints import hints_for  # noqa: E402


def load_limits(root: Path = ROOT) -> dict:
    import tomllib  # Python 3.11+: the image, CI and the host's python3; the hook never needs it

    with (root / "pyproject.toml").open("rb") as f:
        return tomllib.load(f)["tool"]["lint-limits"]


FRONTEND_SUFFIXES = (".ts", ".tsx")


def _limit_for(rel: str, limits: dict) -> int | None:
    """The line limit for `rel`, or None for a file the length check doesn't cover.

    .py files have `max-lines`. Frontend .ts/.tsx files (tests included) have
    `frontend-max-lines`, when the table sets it.
    """
    if rel.endswith(".py"):
        return limits["max-lines"]
    if rel.startswith("frontend/") and rel.endswith(FRONTEND_SUFFIXES):
        return limits.get("frontend-max-lines")
    return None


def _split_hint(rel: str) -> str:
    if rel.endswith(".py"):
        return (
            "move each group of related functions or classes into its own module, and import "
            "them from here if callers need the old path"
        )
    return (
        "move each component, hook or group of helpers into its own file, and import them from here"
    )


def file_length_problems(tracked: list[str], limits: dict, root: Path = ROOT) -> list[str]:
    """One message per tracked file over its limit, or whose ceiling no longer matches it."""
    ceilings: dict = limits.get("ceilings", {})
    problems: list[str] = []
    for rel in sorted(tracked):
        limit = _limit_for(rel, limits)
        path = root / rel
        if limit is None or not path.is_file():
            continue
        n = len(path.read_text(encoding="utf-8").splitlines())
        ceiling = ceilings.get(rel)
        if ceiling is None:
            if n > limit:
                problems.append(
                    f"{rel}: {n} lines, over the {limit}-line limit. Split it by responsibility: "
                    f"{_split_hint(rel)}. Don't add a ceiling: "
                    "that needs an issue and the user's sign-off."
                )
            continue
        cap, issue = ceiling["lines"], ceiling["issue"]
        if n > cap:
            problems.append(
                f"{rel}: {n} lines, over its ceiling of {cap} (#{issue}). The file is capped "
                f"until #{issue} splits it: move what you added into a new module. Split the "
                "file, don't raise the ceiling."
            )
        elif n <= limit:
            problems.append(
                f"{rel}: {n} lines, now within the {limit}-line limit: remove its ceiling "
                f"from {CONFIG_TABLE}."
            )
        elif n < cap:
            problems.append(
                f"{rel}: {n} lines, under its ceiling of {cap} (#{issue}): lower its ceiling "
                f"to {n} in {CONFIG_TABLE}, so it can't grow back."
            )
    tracked_set = set(tracked)
    for rel in sorted(set(ceilings) - tracked_set):
        problems.append(
            f"{rel}: has a ceiling but isn't a tracked file: remove it from {CONFIG_TABLE}."
        )
    return problems


def _tracked(argv: list[str]) -> list[str]:
    """The tracked files; exits with an error rather than checking an empty list."""
    if "--tracked-stdin" in argv:
        tracked = [line for line in sys.stdin.read().splitlines() if line]
        source = "--tracked-stdin got"
    else:
        result = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True)
        if result.returncode != 0:
            sys.exit("lint.py: git ls-files failed; pipe the list in with --tracked-stdin.")
        tracked = [line for line in result.stdout.splitlines() if line]
        source = "git ls-files returned"
    if not tracked:
        sys.exit(
            f"lint.py: {source} no files, so the file-length check can't run. Run "
            f"`git ls-files | wc -l` in {ROOT}: if it prints 0 there too, git can't read the "
            "index (a concurrent git command, or a git too old for the index format)."
        )
    return tracked


def _ruff() -> bool:
    cmd = [sys.executable, "-m", "ruff", "check", "--output-format", "concise", "."]
    result = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True)
    print((result.stdout + result.stderr).rstrip())
    hints = hints_for(result.stdout)
    if hints:
        print("\nHow to fix the size limits above:")
        for hint in hints:
            print(f"- {hint}")
    return result.returncode == 0


def main(argv: list[str]) -> int:
    tracked = _tracked(argv)
    ok = True if "--length-only" in argv else _ruff()
    problems = file_length_problems(tracked, load_limits())
    for p in problems:
        print(p)
    if problems:
        print(f"\n{len(problems)} file-length problem(s).")
        return 1
    print("File lengths OK.")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
