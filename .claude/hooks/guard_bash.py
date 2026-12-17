#!/usr/bin/env python3
"""PreToolUse(Bash) guard: the deterministic CLAUDE.md rules about commits and deploys.

- No commits on `main` (it only changes through a PR; see `make merge`).
- A dependency manifest change must ship with its lockfile (CI installs --locked/--frozen-lockfile).
  A pyproject.toml change confined to [tool.*] (other than [tool.uv]) can't move uv.lock, so it
  passes on its own.
- No `fly deploy` from a dirty tree (Fly builds from the working tree, not git).
- Factory-setup sprint: `gh pr create` must target SPRINT_BASE; `make merge` (targets main) is off.
"""

import json
import re
import subprocess
import sys
from pathlib import Path

import tomllib

# Start of a command: line start, or after ; & | ( $( — not text inside a message or body.
# Backticks are deliberately not an anchor: they're Markdown code spans far more often than
# command substitution in what an agent sends.
CMD = r"(?:^|[;&|(]|\$\()\s*"

# Factory-setup sprint: PRs target this branch, never main. Set to None when the sprint ends.
SPRINT_BASE = "factory-setup"

LOCKS = {"pyproject.toml": "uv.lock", "frontend/package.json": "frontend/pnpm-lock.yaml"}


def deny(reason: str) -> None:
    # A denial skips the whole command, including any file it was about to write (a heredoc
    # commit message, say): say so, or the next step trusts a file that doesn't exist.
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": f"{reason} Nothing in this command ran.",
                }
            }
        )
    )
    sys.exit(0)


def git(cwd: str, *args: str) -> str:
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


def _git_file(cwd: str, spec: str) -> str | None:
    """A file's text at a git spec (`HEAD:path`, `:path` for the index), or None if absent."""
    r = subprocess.run(["git", "-C", cwd, "show", spec], capture_output=True, text=True)
    return r.stdout if r.returncode == 0 else None


def _lock_relevant(doc: dict) -> tuple[dict, object]:
    """pyproject.toml minus the [tool.*] tables uv ignores ([tool.uv] stays: it shapes the lock)."""
    return {k: v for k, v in doc.items() if k != "tool"}, doc.get("tool", {}).get("uv")


def only_tool_config_changed(cwd: str, added_in_command: bool) -> bool:
    """True if the pyproject.toml about to be committed differs from HEAD's only in [tool.*].

    The new text is the working tree's when this same command `git add`s it, else the index's.
    Anything unreadable (no HEAD copy, bad TOML) counts as a real change: the rule fails closed.
    """
    old = _git_file(cwd, "HEAD:pyproject.toml")
    if added_in_command:
        try:
            new = (Path(cwd) / "pyproject.toml").read_text(encoding="utf-8")
        except OSError:
            return False
    else:
        new = _git_file(cwd, ":pyproject.toml")
    if old is None or new is None:
        return False
    try:
        return _lock_relevant(tomllib.loads(old)) == _lock_relevant(tomllib.loads(new))
    except tomllib.TOMLDecodeError:
        return False


data = json.load(sys.stdin)
cmd = data.get("tool_input", {}).get("command", "") or ""
cwd = data.get("cwd") or "."

if re.search(CMD + r"git\b[^;&|\n]*\bcommit\b", cmd, re.M):
    if git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main":
        deny(
            "Commit blocked: you are on `main`, which only changes through a PR. "
            "Create a branch first (`git switch -c <branch>`)."
        )
    # Files about to be committed: already staged, plus anything `git add`-ed in this same command.
    staged = set(git(cwd, "diff", "--cached", "--name-only").splitlines())
    added: set[str] = set()
    for m in re.finditer(r"\bgit\s+add\s+([^;&|]+)", cmd):
        added |= {t for t in m.group(1).split() if not t.startswith("-")}
    staged |= added
    for manifest, lock in LOCKS.items():
        if manifest in staged and lock not in staged:
            if manifest == "pyproject.toml" and only_tool_config_changed(
                cwd, "pyproject.toml" in added
            ):
                continue
            deny(
                f"Commit blocked: `{manifest}` is staged without `{lock}`. Docker and CI install "
                f"from the lockfile and fail on a stale one. Regenerate and stage `{lock}` too."
            )

if re.search(CMD + r"(fly|flyctl)\s+deploy\b", cmd, re.M):
    if git(cwd, "status", "--porcelain"):
        deny(
            "`fly deploy` blocked: the working tree has uncommitted changes. Fly builds from the "
            "working tree, not git, so prod would run code git history doesn't show. Commit first."
        )

if SPRINT_BASE:
    if re.search(CMD + r"make\s+merge\b", cmd, re.M):
        deny(
            f"`make merge` blocked: it targets `main`. During the factory-setup sprint, open the "
            f"PR with `gh pr create --base {SPRINT_BASE}`; merging is the user's call."
        )
    for m in re.finditer(CMD + r"gh\s+pr\s+create\b([^;&|\n]*)", cmd, re.M):
        base = re.search(r"(?:--base|-B)[=\s]+(\S+)", m.group(1))
        if not base or base.group(1).strip("'\"") != SPRINT_BASE:
            deny(
                f"PR blocked: during the factory-setup sprint, training branches target "
                f"`{SPRINT_BASE}`. Add `--base {SPRINT_BASE}`."
            )

sys.exit(0)
