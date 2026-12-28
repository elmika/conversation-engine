#!/usr/bin/env python3
"""PreToolUse(Bash) guard: the deterministic CLAUDE.md rules about commits and deploys.

- No commits on `main` (it only changes through a PR; see `make merge`).
- A `git commit` runs on its own, or after `git add` only: this hook runs before any of the command
  does, so it can't see what an earlier write in the same command would change.
- The files about to be committed (staged, `git add`-ed in the same command, or `commit -a`) pass
  the content rules guard_edits.py applies to each edit (content_rules.py): a file written by
  the shell, a formatter or `ruff --fix` is checked before it lands (issue #76).
- No shell writes to repo files (`>`, `>>`, `tee`, `sed -i`, `perl -i`): they skip guard_edits.py.
  Paths outside the repo and gitignored ones (except sections/) are fine. Known gaps: cp, mv,
  `python -c`, and targets the shell expands; the commit check still reads what they wrote.
- A dependency manifest change must ship with its lockfile (CI installs --locked/--frozen-lockfile).
  A pyproject.toml change confined to [tool.*] (other than [tool.uv]) can't move uv.lock, so it
  passes on its own.
- No `fly deploy` from a dirty tree (Fly builds from the working tree, not git).
- Factory-setup sprint: `gh pr create` must target SPRINT_BASE; `make merge` (targets main) is off.
"""

import difflib
import json
import os
import re
import shlex
import subprocess
import sys
from pathlib import Path

import content_rules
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
    r = subprocess.run(
        ["git", "-C", cwd, "show", spec], capture_output=True, text=True, errors="replace"
    )
    return r.stdout if r.returncode == 0 else None


# ── Reading the command as the shell would ────────────────────────────────────

# `<<EOF`, `<<-'EOF'`, `<< "EOF"`; not `<<<` (a here-string, which has no body).
HEREDOC = re.compile(r"(?<!<)<<(?!<)-?[ \t]*(['\"]?)([A-Za-z_][A-Za-z0-9_]*)\1")
ASSIGNMENT = re.compile(r"[A-Za-z_][A-Za-z0-9_]*=")
GIT_OPTS_WITH_ARG = {"-C", "-c", "--git-dir", "--work-tree", "--namespace"}


def strip_heredocs(cmd: str) -> str:
    """The command without heredoc bodies: their text is data, never a command."""
    kept: list[str] = []
    pending: list[str] = []  # delimiters still to close, in order
    for line in cmd.split("\n"):
        if pending:
            if line.strip() == pending[0]:
                pending.pop(0)
            continue
        kept.append(line)
        pending = [m.group(2) for m in HEREDOC.finditer(line)]
    return "\n".join(kept)


OPERATOR_CHARS = "();<>|&\n"
# shlex in posix mode drops quotes, so a quoted `>` would come back as a bare operator. Quoted (and
# backslash-escaped) operator characters are swapped for private-use ones first. Words keep them
# (a path with a quoted `&` stays a path in the repo all the same); show() swaps them back.
MASK = {c: chr(0xE000 + i) for i, c in enumerate(OPERATOR_CHARS)}
UNMASK = str.maketrans({v: k for k, v in MASK.items()})


def mask_quoted(cmd: str) -> str:
    out, quote, escaped = [], "", False
    for ch in cmd:
        if escaped:
            out.append(MASK.get(ch, ch))
            escaped = False
        elif ch == "\\" and quote != "'":
            out.append(ch)
            escaped = True
        elif quote:
            out.append(ch if ch == quote else MASK.get(ch, ch))
            quote = "" if ch == quote else quote
        else:
            out.append(ch)
            quote = ch if ch in "'\"" else ""
    return "".join(out)


def simple_commands(cmd: str) -> list[list[str]]:
    """The command's simple commands, split on ; && || | & ( ) and newlines.

    Quoted strings stay single words (so `"a > b"` is not a redirect) and redirect operators
    (`>`, `>>`, `2>`'s `>`, `>&`, `&>`) stay inside the simple command. Leading `VAR=x`
    assignments are dropped. A command that doesn't parse (an open quote) gives no commands.
    """
    lex = shlex.shlex(
        mask_quoted(strip_heredocs(cmd)), posix=True, punctuation_chars=OPERATOR_CHARS
    )
    lex.whitespace = " \t\r"
    lex.whitespace_split = True
    try:
        tokens = list(lex)
    except ValueError:
        return []
    commands: list[list[str]] = []
    words: list[str] = []
    for token in tokens:
        if token and set(token) <= set("();&|\n"):
            commands.append(words)
            words = []
        else:
            words.append(token)  # still masked, so a quoted `>` never reads as an operator
    commands.append(words)
    for words in commands:
        while words and ASSIGNMENT.match(words[0]):
            words.pop(0)
    return [w for w in commands if w]


def git_subcommand(words: list[str]) -> tuple[str, int]:
    """(`commit`, index of its first argument) for `git -C x commit …`; ("", 0) if not git."""
    if not words or Path(words[0]).name != "git":
        return "", 0
    i = 1
    while i < len(words) and words[i].startswith("-"):
        i += 2 if words[i] in GIT_OPTS_WITH_ARG else 1
    return (words[i], i + 1) if i < len(words) else ("", 0)


def is_operator(word: str) -> bool:
    return re.fullmatch(r"[<>&|]+", word) is not None


def without_redirects(args: list[str]) -> list[str]:
    """Arguments minus redirects: the operator, its target, and an fd number before it (`2>`)."""
    kept: list[str] = []
    skip = False
    for arg in args:
        if skip:
            skip = False
        elif is_operator(arg):
            skip = True
            if kept and kept[-1].isdigit():
                kept.pop()
        else:
            kept.append(arg)
    return kept


def show(words: list[str]) -> str:
    return " ".join(w if is_operator(w) else shlex.quote(w.translate(UNMASK)) for w in words)


# ── Shell writes to repo files ───────────────────────────────────────────────

REDIRECTS = {">", ">>", ">|", "&>", "&>>"}
SCRIPT_OPTS = {"sed": "ef", "perl": "eE"}  # short options whose argument is the script


def in_place_files(name: str, args: list[str]) -> list[str]:  # noqa: C901  # #91
    """The files `sed -i …` / `perl -pi …` rewrite; [] if it doesn't edit in place."""
    in_place, script_given, files = False, False, []
    i = 0
    while i < len(args):
        arg = args[i]
        if arg == "--":
            files += args[i + 1 :]
            break
        if arg.startswith("--"):
            in_place |= arg.split("=")[0] == "--in-place"
            if arg in ("--expression", "--file"):
                script_given, i = True, i + 1
            script_given |= arg.startswith(("--expression=", "--file="))
        elif arg.startswith("-") and len(arg) > 1:
            for j, ch in enumerate(arg[1:], start=1):
                if ch == "i":  # anything after it is the backup suffix
                    in_place = True
                    break
                if ch in SCRIPT_OPTS[name]:
                    script_given = True
                    if j == len(arg) - 1:  # the script is the next word
                        i += 1
                    break
        elif arg:  # macOS `sed -i ''` gives an empty word: a suffix, not a file
            files.append(arg)
        i += 1
    if not in_place:
        return []
    return files if script_given else files[1:]  # else the first one is the script


def write_targets(words: list[str]) -> list[tuple[str, str]]:
    """(form, target) for each file this simple command writes by redirect, tee or sed/perl -i."""
    found = []
    for i, word in enumerate(words[:-1]):
        nxt = words[i + 1]
        if word in REDIRECTS or (word == ">&" and not re.fullmatch(r"\d*-?", nxt)):
            found.append((word, nxt))
    name = Path(words[0]).name
    args = without_redirects(words[1:])
    if name == "tee":
        found += [("tee", a) for a in args if not a.startswith("-")]
    elif name in SCRIPT_OPTS:
        found += [(f"{name} -i", a) for a in in_place_files(name, args)]
    return found


def repo_file(target: str, cwd: str, top: str) -> str | None:
    """`target` relative to the repo if writing it bypasses the edit guard, else None.

    Allowed: paths outside the repo (/tmp, the scratchpad, /dev/null), gitignored paths other
    than sections/, and targets the shell expands ($VAR, globs, ~): those can't be resolved here,
    and the commit check still reads what they wrote.
    """
    if not target or target.startswith("~") or re.search(r"[$*?\[`]", target):
        return None
    root = Path(top).resolve()
    try:
        rel = (Path(cwd) / target).resolve().relative_to(root)
    except ValueError:
        return None
    if rel.parts[:1] == ("sections",):
        return rel.as_posix()
    if not rel.parts or rel.parts[0] == ".git":
        return None
    ignored = subprocess.run(["git", "-C", str(root), "check-ignore", "-q", rel.as_posix()])
    return None if ignored.returncode == 0 else rel.as_posix()


# ── git commit: what is about to be committed ────────────────────────────────


def commits_all(args: list[str]) -> bool:
    """True for `commit -a`, `-am …`, `--all`."""
    for arg in args:
        if arg == "--all":
            return True
        if arg.startswith("-") and not arg.startswith("--"):
            for ch in arg[1:]:
                if ch == "a":
                    return True
                if ch in "mFCctS":  # takes an argument: the rest isn't flags
                    break
    return False


def added_by(cwd: str, args: list[str]) -> set[str]:
    """Repo-relative paths `git add <args>` would stage, as git itself resolves them."""
    r = subprocess.run(
        ["git", "-C", cwd, "add", "--dry-run", *args], capture_output=True, text=True
    )
    if r.returncode == 0:
        return {
            line[5:-1]
            for line in r.stdout.splitlines()
            if line.startswith("add '") and line.endswith("'")
        }
    # A pathspec git can't resolve (a file not there yet): fall back to the words themselves.
    prefix = git(cwd, "rev-parse", "--show-prefix")
    return {prefix + a for a in args if not a.startswith("-")}


def added_lines(old: str, new: str) -> str:
    """The lines `new` adds to `old` (inserted or replacing), as one text."""
    a, b = old.splitlines(), new.splitlines()
    ops = difflib.SequenceMatcher(None, a, b, autojunk=False).get_opcodes()
    return "\n".join(
        "\n".join(b[j1:j2]) for tag, _, _, j1, j2 in ops if tag in ("insert", "replace")
    )


notes: list[str] = []  # said once at the end, when nothing denies


def _lock_relevant(doc: dict) -> tuple[dict, object]:
    """pyproject.toml minus the [tool.*] tables uv ignores ([tool.uv] stays: it shapes the lock)."""
    return {k: v for k, v in doc.items() if k != "tool"}, doc.get("tool", {}).get("uv")


def only_tool_config_changed(cwd: str, added_in_command: bool) -> bool:
    """True if the pyproject.toml about to be committed differs from HEAD's only in [tool.*].

    The new text is the working tree's when this same command `git add`s it, else the index's.
    Anything unreadable (no HEAD copy, bad TOML) counts as a real change: the rule fails closed.
    """
    old = _git_file(cwd, "HEAD:pyproject.toml")
    new: str | None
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

commands = simple_commands(cmd)
commit_at = next((i for i, w in enumerate(commands) if git_subcommand(w)[0] == "commit"), None)

if commit_at is not None:
    if git(cwd, "rev-parse", "--abbrev-ref", "HEAD") == "main":
        deny(
            "Commit blocked: you are on `main`, which only changes through a PR. "
            "Create a branch first (`git switch -c <branch>`)."
        )
    # This hook runs before any of the command does: a write earlier in it isn't on disk yet.
    for words in commands[:commit_at]:
        if git_subcommand(words)[0] != "add":
            deny(
                f"Commit blocked: `{show(words)}` runs before `git commit` in the same "
                "command, so the guard can't see what it writes. Write first, then commit as its "
                "own command so the guard sees the final content."
            )
    # Files about to be committed: already staged (read from the index), plus anything `git add`-ed
    # in this same command or picked up by `commit -a` (read from the working tree).
    staged = set(git(cwd, "diff", "--cached", "--name-only").splitlines())
    added: set[str] = set()
    for words in commands[:commit_at]:
        _, first = git_subcommand(words)
        added |= added_by(cwd, without_redirects(words[first:]))
    words = commands[commit_at]
    if commits_all(words[git_subcommand(words)[1] :]):
        added |= set(git(cwd, "diff", "--name-only").splitlines())
    staged |= added

    top = git(cwd, "rev-parse", "--show-toplevel") or cwd
    rules_root = Path(os.environ.get("CLAUDE_PROJECT_DIR") or top)
    for rel in sorted(staged):
        if not content_rules.applies_to(rel):
            continue
        text: str | None
        if rel in added:
            try:
                text = (Path(top) / rel).read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue  # deleted: nothing to check
        else:
            text = _git_file(cwd, f":{rel}")
            if text is None:
                continue
        try:
            reason = content_rules.check(
                rules_root, rel, text, added_lines(_git_file(cwd, f"HEAD:{rel}") or "", text)
            )
        except content_rules.RulesDidNotRun as exc:
            notes.append(
                f"The {exc.check} check didn't run on {rel} at commit ({exc}). Run `{exc.command}`."
            )
            continue
        if reason:
            deny(
                f"Commit blocked: `{rel}`, as it would be committed, breaks a rule the edit guard "
                f"enforces (however the file was written).\n\n{reason}"
            )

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

top = git(cwd, "rev-parse", "--show-toplevel")
for words in commands if top else []:
    for form, target in write_targets(words):
        written = repo_file(target, cwd, top)
        if written:
            deny(
                f"Shell write blocked: `{form} {target}` writes `{written}`, a repo file the edit "
                "guard (guard_edits.py) never sees. Use the Edit or Write tool. Scratch output "
                "goes in the session scratchpad or /tmp."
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

if notes:
    print(
        json.dumps(
            {
                "hookSpecificOutput": {
                    "hookEventName": "PreToolUse",
                    "additionalContext": "\n".join(notes),
                }
            }
        )
    )
sys.exit(0)
