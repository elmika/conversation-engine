"""The tracked files a check reads, and the error when that list is empty (#99).

While the host replaces the git index, git in a container can see an empty one and still exit 0.
A check that then reads nothing passes, or blames every file for being untracked. So the host can
supply the list, and an empty list from any source ends the run.

Stdlib only: the pre-push hook and CI run the checks without installing the project.
"""

from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path


def _git_ls_files(root: Path) -> list[str] | None:
    try:
        result = subprocess.run(["git", "ls-files"], cwd=root, capture_output=True, text=True)
    except OSError:
        return None
    return result.stdout.splitlines() if result.returncode == 0 else None


def tracked_files(argv: list[str], root: Path) -> list[str] | None:
    """Repo-relative tracked files, or None when git is missing or fails.

    The first source that applies is used, without falling back to the next: stdin with
    --tracked-stdin (`make lint`), TRACKED_FILES if it is set, even to nothing
    (`make test-backend`), else `git ls-files` in root (CI, the pre-push hook).
    """
    if "--tracked-stdin" in argv:
        source, listed = "--tracked-stdin got", sys.stdin.read().splitlines()
    elif "TRACKED_FILES" in os.environ:
        source, listed = "TRACKED_FILES has", os.environ["TRACKED_FILES"].splitlines()
    else:
        source, listed = "git ls-files returned", _git_ls_files(root)
        if listed is None:
            return None
    tracked = [line for line in listed if line]
    if not tracked:
        sys.exit(
            f"{source} no files: the index came back empty, so there is nothing to check. Run "
            "`git ls-files | wc -l` on the host: if it prints a number above 0, another git "
            "command was replacing the index, so run this again."
        )
    return tracked
