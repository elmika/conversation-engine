#!/usr/bin/env python3
"""PreToolUse(Bash) guard: the deterministic CLAUDE.md rules about commits and deploys.

- No commits on `main` (it only changes through a PR; see `make merge`).
- A dependency manifest change must ship with its lockfile (CI installs --locked/--frozen-lockfile).
- No `fly deploy` from a dirty tree (Fly builds from the working tree, not git).
- Factory-setup sprint: `gh pr create` must target SPRINT_BASE; `make merge` (targets main) is off.
"""

import json
import re
import subprocess
import sys

# Start of a command: line start, or after ; & | ( $( — not text inside a message or body.
# Backticks are deliberately not an anchor: they're Markdown code spans far more often than
# command substitution in what an agent sends.
CMD = r"(?:^|[;&|(]|\$\()\s*"

# Factory-setup sprint: PRs target this branch, never main. Set to None when the sprint ends.
SPRINT_BASE = "factory-setup"

LOCKS = {"pyproject.toml": "uv.lock", "frontend/package.json": "frontend/pnpm-lock.yaml"}


def deny(reason: str) -> None:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "permissionDecision": "deny",
                    "permissionDecisionReason": reason,
                }
            }
        )
    )
    sys.exit(0)


def git(cwd: str, *args: str) -> str:
    r = subprocess.run(["git", "-C", cwd, *args], capture_output=True, text=True)
    return r.stdout.strip() if r.returncode == 0 else ""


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
    for m in re.finditer(r"\bgit\s+add\s+([^;&|]+)", cmd):
        staged |= {t for t in m.group(1).split() if not t.startswith("-")}
    for manifest, lock in LOCKS.items():
        if manifest in staged and lock not in staged:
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
