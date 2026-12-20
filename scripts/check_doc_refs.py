"""Fail when a file mentions a docs/ path, code path or relative Markdown link that doesn't exist.

Moving or deleting a file silently strands every pointer to it. This catches three forms:
- a `docs/<path>` mention anywhere in the scanned files;
- a code path (`app/….py`, `scripts/….py`, `tests/….py`, `frontend/….ts(x)`) anywhere in the
  scanned files (#86). Docs often write a frontend path relative to `frontend/`
  (`app/admin/page.tsx`, `tests/utils.tsx`), so a .ts/.tsx path also passes if it exists under
  `frontend/`. Files that are history and name old paths on purpose are exempt from this form:
  `docs/adr/` (an ADR records a move by naming the old path) and `docs/roadmap.md` (its done
  items describe the tree as it was);
- a relative `[text](target.md)` link inside a Markdown file (resolved from that file).
A file is scanned, and a target passes, only if git tracks it. `make lint` also counts new files
git doesn't ignore as tracked, so a doc is checked before its first commit. A link to a file you
then forget to commit passes there; CI and the pre-push hook catch it.

Stdlib only, so CI can run it without installing the project.
Usage: python3 scripts/check_doc_refs.py
       <list of files> | python scripts/check_doc_refs.py --tracked-stdin   (`make lint`: the
       host supplies the list)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

# Scanned: these files, plus every file with one of the suffixes under each tree.
SCAN_FILES = {"CLAUDE.md", "README.md", "Makefile"}
SCAN_TREES = {
    "docs": (".md",),
    ".claude": (".md",),
    "prompts": (".md",),
    "scripts": (".py",),
    "app": (".py",),
    "frontend": (".ts", ".tsx"),
}
SKIP_DIRS = {"node_modules", ".next"}  # only matters without git, when the disk is walked
HISTORY = ("docs/adr/", "docs/roadmap.md")  # exempt from the code-path check

DOCS_PATH = re.compile(r"(?<![\w/.-])docs/[\w./-]*\w\.(?:md|ya?ml|json)")
CODE_PATH = re.compile(r"(?<![\w/.-])(?:app|scripts|tests|frontend)/[\w./-]*\w\.(?:py|tsx?)(?!\w)")
MD_LINK = re.compile(r"\]\(([^)\s#:]+\.md)(?:#[^)]*)?\)")


def _git(*args: str) -> subprocess.CompletedProcess[str] | None:
    try:
        return subprocess.run(["git", *args], cwd=ROOT, capture_output=True, text=True)
    except OSError:
        return None


def _tracked(argv: list[str]) -> set[Path] | None:
    """Tracked files: from stdin with --tracked-stdin, else from git, else None (no git)."""
    if "--tracked-stdin" in argv:
        return {ROOT / line for line in sys.stdin.read().splitlines() if line}
    result = _git("ls-files")
    if result is None or result.returncode != 0:
        return None
    return {ROOT / line for line in result.stdout.splitlines()}


def _resolves(target: Path, tracked: set[Path] | None) -> bool:
    """A target resolves only if git tracks it: a file that exists on one machine but
    isn't committed (including a gitignored private doc) is a broken link for everyone else.
    """
    if tracked is None:
        return target.exists()
    return target in tracked


def _code_path_resolves(path: str, root: Path, tracked: set[Path] | None) -> bool:
    if _resolves(root / path, tracked):
        return True
    return path.endswith((".ts", ".tsx")) and _resolves(root / "frontend" / path, tracked)


def _is_scanned(rel: Path) -> bool:
    if rel.as_posix() in SCAN_FILES:
        return True
    suffixes = SCAN_TREES.get(rel.parts[0]) if len(rel.parts) > 1 else None
    if not suffixes:
        return False
    return rel.suffix in suffixes and not SKIP_DIRS & set(rel.parts)


def _scanned_files(tracked: set[Path] | None, root: Path) -> list[Path]:
    # With git, scan tracked files only, so gitignored local notes are never checked and a
    # local node_modules is never walked.
    candidates = tracked if tracked is not None else root.rglob("*")
    return sorted(
        p for p in candidates if p.is_relative_to(root) and _is_scanned(p.relative_to(root))
    )


def _broken_in_line(path: Path, line: str, root: Path, tracked: set[Path] | None) -> list[str]:
    """The broken references in one line of a scanned file, as `<target> does not exist` texts."""
    rel = path.relative_to(root)
    broken = [
        m.group(0) for m in DOCS_PATH.finditer(line) if not _resolves(root / m.group(0), tracked)
    ]
    if not rel.as_posix().startswith(HISTORY):
        broken += [
            m.group(0)
            for m in CODE_PATH.finditer(line)
            if not _code_path_resolves(m.group(0), root, tracked)
        ]
    if path.suffix == ".md":
        broken += [
            f"link {m.group(1)}"
            for m in MD_LINK.finditer(line)
            if not _resolves((path.parent / m.group(1)).resolve(), tracked)
        ]
    return [f"{target} does not exist" for target in broken]


def broken_refs(tracked: set[Path] | None, root: Path = ROOT) -> list[str]:
    """Broken references in the scanned files under root; tracked=None checks the disk instead."""
    return [
        f"{path.relative_to(root)}:{lineno}: {problem}"
        for path in _scanned_files(tracked, root)
        if path.is_file()
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1)
        for problem in _broken_in_line(path, line, root, tracked)
    ]


def main() -> int:
    tracked = _tracked(sys.argv[1:])
    if tracked is None:
        print("git unavailable: checking every file on disk, gitignored ones included.")
    problems = broken_refs(tracked)
    for p in problems:
        print(p)
    if problems:
        print(
            f"\n{len(problems)} broken reference(s). Point each one at the file's new location "
            "(`git log --follow --name-status -- <old path>` shows where it went), or remove it "
            "if the file is gone for good."
        )
        return 1
    print("Doc references OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
