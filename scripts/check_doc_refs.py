"""Fail when a file mentions a docs/ path or a relative Markdown link that doesn't exist.

Moving or deleting a doc silently strands every pointer to it. This catches both
forms: a `docs/<path>` mention anywhere in the scanned files, and a relative
`[text](target.md)` link inside a Markdown file (resolved from that file).
A file is scanned, and a target passes, only if git tracks it, so local and CI results match.

Stdlib only, so CI can run it without installing the project.
Usage: python3 scripts/check_doc_refs.py
       git ls-files | python scripts/check_doc_refs.py --tracked-stdin   (where git is missing,
       e.g. the Docker image `make lint` uses: the host supplies the tracked list)
"""

from __future__ import annotations

import re
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

SCAN_GLOBS = [
    "CLAUDE.md",
    "README.md",
    "Makefile",
    "docs/**/*.md",
    ".claude/**/*.md",
    "prompts/**/*.md",
    "scripts/**/*.py",
    "app/**/*.py",
]

DOCS_PATH = re.compile(r"(?<![\w/.-])docs/[\w./-]*\w\.(?:md|ya?ml|json)")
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


def broken_refs(tracked: set[Path] | None, root: Path = ROOT) -> list[str]:
    """Broken references in the scanned files under root; tracked=None checks the disk instead."""
    problems: list[str] = []
    globbed = {p for g in SCAN_GLOBS for p in root.glob(g) if p.is_file()}
    # Scan tracked files only, so gitignored local notes are never checked.
    files = sorted(globbed if tracked is None else globbed & tracked)
    for path in files:
        rel = path.relative_to(root)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in DOCS_PATH.finditer(line):
                if not _resolves(root / match.group(0), tracked):
                    problems.append(f"{rel}:{lineno}: {match.group(0)} does not exist")
            if path.suffix == ".md":
                for match in MD_LINK.finditer(line):
                    target = (path.parent / match.group(1)).resolve()
                    if not _resolves(target, tracked):
                        problems.append(f"{rel}:{lineno}: link {match.group(1)} does not exist")
    return problems


def main() -> int:
    tracked = _tracked(sys.argv[1:])
    if tracked is None:
        print("git unavailable: checking every file on disk, gitignored ones included.")
    problems = broken_refs(tracked)
    for p in problems:
        print(p)
    if problems:
        print(
            f"\n{len(problems)} broken doc reference(s). Point each one at the doc's new "
            "location, or remove it if the doc is gone for good."
        )
        return 1
    print("Doc references OK.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
