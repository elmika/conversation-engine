"""`make typecheck`, CI and the pre-push hook: mypy, then a count of the errors ignored on a line.

mypy reads [tool.mypy] in pyproject.toml. Its `files` are the trees both halves cover.

An error that was there when a tree came in carries `# type: ignore[<code>]  # #<issue>` on its
own line, and [tool.typecheck.ignores] holds how many each file has. The count may only go down:
- a new error fails in mypy, because its line has no ignore;
- a new ignore puts the file over its count (a file with no entry has a count of 0);
- a fixed error fails in mypy until its ignore goes, then here until the count comes down.
Each code counts, so adding a second one to an existing ignore is over the count too.

Known limit: fixing one error and ignoring a new one in the same file keeps the count level.

Usage: python scripts/typecheck.py                (CI and the pre-push hook, where git is available)
       <list of files> | python scripts/typecheck.py --tracked-stdin   (`make typecheck`)
"""

from __future__ import annotations

import io
import re
import subprocess
import sys
import tokenize
from pathlib import Path

from tracked_files import tracked_files

ROOT = Path(__file__).resolve().parent.parent
CONFIG_TABLE = "[tool.typecheck.ignores] in pyproject.toml"

# mypy also takes an ignore that follows another comment, such as a noqa, on the same line.
IGNORE = re.compile(r"#\s*type:\s*ignore\b\s*(?:\[(?P<codes>[^\]]*)\])?(?P<rest>.*)")
ISSUE = re.compile(r"\s*#\s*#\d+")
MYPY_COMMENT = re.compile(r"#\s*mypy:")

FIX_THE_TYPE = "Fix the type: guard the None, annotate the variable, or use a second name"


def load_config(root: Path = ROOT) -> tuple[list[str], dict]:
    """The trees to check, and the ignores each file may have."""
    import tomllib  # Python 3.11+, as in scripts/lint.py

    with (root / "pyproject.toml").open("rb") as f:
        tool = tomllib.load(f)["tool"]
    return tool["mypy"]["files"], tool.get("typecheck", {}).get("ignores", {})


def _comments(source: str) -> list[tuple[int, str]]:
    """Every real comment with its line number: the same words in a string don't count."""
    tokens = tokenize.generate_tokens(io.StringIO(source).readline)
    return [(t.start[0], t.string) for t in tokens if t.type == tokenize.COMMENT]


def scan(rel: str, source: str) -> tuple[int, list[str]]:
    """How many errors the file ignores, and what is wrong with how it does it."""
    count, problems = 0, []
    for line, comment in _comments(source):
        if MYPY_COMMENT.search(comment):
            problems.append(
                f"{rel}:{line}: a mypy settings comment can switch off the whole file: remove it, "
                "and fix the types."
            )
        ignore = IGNORE.search(comment)
        if ignore is None:
            continue
        codes = [c for c in (ignore["codes"] or "").split(",") if c.strip()]
        count += max(len(codes), 1)
        if not codes or not ISSUE.match(ignore["rest"]):
            problems.append(
                f"{rel}:{line}: an ignore names its error code and its issue: "
                "`# type: ignore[<code>]  # #<issue>`. A new one needs the user's sign-off: fix "
                "the type instead."
            )
    return count, problems


def _count_problem(rel: str, count: int, entry: dict | None) -> str | None:
    if entry is None:
        if count == 0:
            return None
        return (
            f"{rel}: {count} type ignore(s), and the file has no entry in {CONFIG_TABLE}. "
            f"{FIX_THE_TYPE}. Don't add an entry: that needs an issue and the user's sign-off."
        )
    cap, issue = entry["ignores"], entry["issue"]
    if count > cap:
        return (
            f"{rel}: {count} type ignores, over its count of {cap} (#{issue}). {FIX_THE_TYPE}. "
            "Fix the type, don't raise the count."
        )
    if count == 0:
        return f"{rel}: no type ignores left: remove its entry from {CONFIG_TABLE}."
    if count < cap:
        return (
            f"{rel}: {count} type ignores, under its count of {cap} (#{issue}): lower to {count} "
            f"in {CONFIG_TABLE}, so it can't grow back."
        )
    return None


def ignore_problems(
    tracked: list[str], trees: list[str], ignores: dict, root: Path = ROOT
) -> list[str]:
    """One message per bad ignore, per count that doesn't match, and per entry with no file."""
    prefixes = tuple(f"{tree}/" for tree in trees)
    covered = [
        rel
        for rel in sorted(tracked)
        if rel.endswith(".py") and rel.startswith(prefixes) and (root / rel).is_file()
    ]
    problems: list[str] = []
    for rel in covered:
        try:
            count, found = scan(rel, (root / rel).read_text(encoding="utf-8"))
        except (tokenize.TokenError, SyntaxError) as e:
            problems.append(f"{rel}: can't be read as Python, so its ignores aren't counted: {e}")
            continue
        problems += found
        mismatch = _count_problem(rel, count, ignores.get(rel))
        if mismatch:
            problems.append(mismatch)
    for rel in sorted(set(ignores) - set(covered)):
        problems.append(
            f"{rel}: has an entry but isn't a tracked .py file under {', '.join(trees)}: remove "
            f"it from {CONFIG_TABLE}."
        )
    return problems


def main(argv: list[str]) -> int:
    tracked = tracked_files(argv, ROOT)
    if tracked is None:
        sys.exit("typecheck.py: git ls-files failed; pipe the list in with --tracked-stdin.")
    mypy_ok = subprocess.run([sys.executable, "-m", "mypy"], cwd=ROOT).returncode == 0
    trees, ignores = load_config()
    problems = ignore_problems(tracked, trees, ignores)
    for p in problems:
        print(p)
    if problems:
        print(f"\n{len(problems)} type-ignore problem(s).")
        return 1
    print("Type ignores OK.")
    return 0 if mypy_ok else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
