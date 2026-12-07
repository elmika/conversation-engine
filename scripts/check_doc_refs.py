"""Fail when a file mentions a docs/ path or a relative Markdown link that doesn't exist.

Moving or deleting a doc silently strands every pointer to it. This catches both
forms: a `docs/<path>` mention anywhere in the scanned files, and a relative
`[text](target.md)` link inside a Markdown file (resolved from that file).

Stdlib only, so CI can run it without installing the project.
Usage: python3 scripts/check_doc_refs.py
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


def scanned_files() -> list[Path]:
    """Tracked files only, so gitignored local notes don't fail CI or differ from it."""
    globbed = {p for g in SCAN_GLOBS for p in ROOT.glob(g) if p.is_file()}
    try:
        out = subprocess.run(
            ["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True
        ).stdout
    except (OSError, subprocess.CalledProcessError):
        return sorted(globbed)
    tracked = {ROOT / line for line in out.splitlines()}
    return sorted(globbed & tracked)


def broken_refs() -> list[str]:
    problems: list[str] = []
    files = scanned_files()
    for path in files:
        rel = path.relative_to(ROOT)
        for lineno, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
            for match in DOCS_PATH.finditer(line):
                if not (ROOT / match.group(0)).exists():
                    problems.append(f"{rel}:{lineno}: {match.group(0)} does not exist")
            if path.suffix == ".md":
                for match in MD_LINK.finditer(line):
                    target = (path.parent / match.group(1)).resolve()
                    if not target.exists():
                        problems.append(f"{rel}:{lineno}: link {match.group(1)} does not exist")
    return problems


def main() -> int:
    problems = broken_refs()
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
