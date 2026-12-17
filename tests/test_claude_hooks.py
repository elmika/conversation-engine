"""Regression tests for the Claude Code PreToolUse hooks in .claude/hooks/.

A hook that crashes doesn't block anything, so a broken guard fails silently. These tests pin both
directions: what each hook blocks, and the look-alikes it must let through (a commit message that
merely mentions `git push`, an `app/api` import).

`make test-backend` mounts the working tree into an image with git and jq, so these run there as in
CI. They skip only where .claude/ isn't present (a bare `docker run` of the image).
"""

import json
import os
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
HOOKS = ROOT / ".claude" / "hooks"

pytestmark = pytest.mark.skipif(not HOOKS.is_dir(), reason=".claude/hooks not in this checkout")

FLY_DEPLOY = "fly" + " deploy"  # split so this file never trips the hook it tests


def _run(script: str, payload: dict, **env_extra: str) -> subprocess.CompletedProcess:
    cmd = [str(HOOKS / script)] if script.endswith(".sh") else [sys.executable, str(HOOKS / script)]
    env = {**os.environ, "CLAUDE_PROJECT_DIR": str(ROOT), **env_extra}
    return subprocess.run(cmd, input=json.dumps(payload), capture_output=True, text=True, env=env)


def _decision(proc: subprocess.CompletedProcess) -> str | None:
    assert proc.returncode == 0, proc.stderr
    if not proc.stdout.strip():
        return None
    return json.loads(proc.stdout)["hookSpecificOutput"].get("permissionDecision")


# ── git guardrails ───────────────────────────────────────────────────────────


@pytest.mark.skipif(shutil.which("jq") is None, reason="block-dangerous-git.sh needs jq")
@pytest.mark.parametrize(
    "command, blocked",
    [
        ("git reset --hard", True),
        ("cd x && git reset HEAD~1 --hard", True),
        ("git push", True),
        ("git -C /r push origin b", True),
        ("echo $(git push)", True),
        ("ls\ngit push", True),
        ("git clean -fd", True),
        ("git clean -n", False),
        ("git branch -D foo", True),
        ("git branch -d foo", False),
        ("git checkout -- .", True),
        ("git restore .", True),
        ("git restore src/a.py", False),
        ("git status && git log", False),
        ("git pushx", False),
        ('git commit -m "never git push or reset --hard"', False),
        ('gh issue create --body "run git push later"', False),
        ('gh pr create --body "never `git push` here"', False),
    ],
)
def test_git_guardrails(command, blocked):
    proc = _run("block-dangerous-git.sh", {"tool_input": {"command": command}})
    assert proc.returncode == (2 if blocked else 0), proc.stderr


# ── guard_bash.py ────────────────────────────────────────────────────────────


@pytest.fixture
def repo(tmp_path):
    """A throwaway git repo on a feature branch with a clean tree."""

    def git(*args):
        subprocess.run(["git", "-C", str(tmp_path), *args], check=True, capture_output=True)

    git("init", "-q", "-b", "feature")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "--allow-empty", "-m", "init")
    return tmp_path, git


def _bash(repo_dir, command):
    return _decision(
        _run("guard_bash.py", {"cwd": str(repo_dir), "tool_input": {"command": command}})
    )


@pytest.mark.parametrize(
    "command, decision",
    [
        ('git commit -m "x"', None),
        ("git add pyproject.toml && git commit -m x", "deny"),
        ("git add pyproject.toml uv.lock && git commit -m x", None),
        ("git add frontend/package.json && git commit -m x", "deny"),
        ("gh pr create --title t", "deny"),
        ("gh pr create --base main --title t", "deny"),
        ("gh pr create --base factory-setup --title t", None),
        ("gh pr create -B factory-setup", None),
        ("make merge BRANCH=x", "deny"),
        ('git commit -m "use make merge later"', None),
        ('git commit -m "`make merge` is blocked"', None),
    ],
)
def test_guard_bash_on_feature_branch(repo, command, decision):
    assert _bash(repo[0], command) == decision


PYPROJECT = """\
[project]
name = "x"
dependencies = ["fastapi==1.0"]

[tool.uv]
no-build = true

[tool.ruff]
line-length = 100
"""


@pytest.fixture
def repo_with_pyproject(repo):
    """The repo with a committed pyproject.toml: dependencies, [tool.uv] and [tool.ruff]."""
    path, git = repo
    (path / "pyproject.toml").write_text(PYPROJECT)
    git("add", "pyproject.toml")
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "pyproject")
    return path, git


@pytest.mark.parametrize(
    "old, new, decision",
    [
        # Tool config uv ignores can't move uv.lock: no lockfile needed.
        ("line-length = 100", "line-length = 120", None),
        # A dependency or [tool.uv] change still needs uv.lock in the same commit.
        ('"fastapi==1.0"', '"fastapi==2.0"', "deny"),
        ("no-build = true", "no-build = false", "deny"),
    ],
)
@pytest.mark.parametrize("pre_staged", [False, True], ids=["added-in-command", "pre-staged"])
def test_guard_bash_lock_rule_ignores_tool_only_pyproject_changes(
    repo_with_pyproject, old, new, decision, pre_staged
):
    path, git = repo_with_pyproject
    (path / "pyproject.toml").write_text(PYPROJECT.replace(old, new))
    if pre_staged:
        git("add", "pyproject.toml")
        command = "git commit -m x"
    else:
        command = "git add pyproject.toml && git commit -m x"
    assert _bash(path, command) == decision


def test_guard_bash_denial_says_nothing_in_the_command_ran(repo):
    """A denial skips the whole command, so a file it was writing (a message) never exists."""
    proc = _run(
        "guard_bash.py",
        {
            "cwd": str(repo[0]),
            "tool_input": {"command": "printf x > msg.txt && gh pr create --title t"},
        },
    )
    reason = json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert reason.endswith("Nothing in this command ran.")


def test_guard_bash_blocks_commit_on_main(repo):
    path, git = repo
    git("switch", "-q", "-c", "main")
    assert _bash(path, 'git commit -m "x"') == "deny"


def test_guard_bash_deploy_needs_clean_tree(repo):
    path, _ = repo
    assert _bash(path, f"{FLY_DEPLOY} -a x") is None
    assert _bash(path, f'git commit -m "{FLY_DEPLOY} later"') is None
    (path / "dirty.txt").write_text("x")
    assert _bash(path, f"{FLY_DEPLOY} -a x") == "deny"
    assert _bash(path, "cd a && " + FLY_DEPLOY.replace("fly", "flyctl")) == "deny"


# ── guard_bash.py: content rules at commit (#76) ─────────────────────────────
# The files are written with write_text, i.e. outside Edit/Write: the route guard_edits never sees.

BAD_IMPORT = "from app.api import routes\n"  # Chat's domain ring importing the API edge


def _put(path, rel, text):
    f = path / rel
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text)


def _commit_raw(git, *paths):
    """Commit with git directly, as if the content was already there before this session."""
    git("add", "-f", *paths)
    git("-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "base")


def _reason(proc):
    return json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]


def test_commit_check_denies_a_staged_layer_violation_with_the_fix(repo):
    path, git = repo
    _put(path, "app/domain/x.py", BAD_IMPORT)
    git("add", "app/domain/x.py")
    proc = _run("guard_bash.py", {"cwd": str(path), "tool_input": {"command": "git commit -m x"}})
    assert _decision(proc) == "deny"
    reason = _reason(proc)
    assert "app/domain/x.py (line 1: app.api" in reason
    assert "Layer model" in reason
    assert "How to fix [layers]" in reason


@pytest.mark.parametrize(
    "command",
    [
        "git add app/domain/x.py && git commit -m x",
        "git add -A && git commit -m x",
        "git add . && git commit -m x",
        "git add app && git commit -m x",
        "git -C . add app/domain/x.py; git commit -m x",
    ],
)
def test_commit_check_reads_files_added_in_the_same_command(repo, command):
    path, _ = repo
    _put(path, "app/domain/x.py", BAD_IMPORT)
    assert _bash(path, command) == "deny"


@pytest.mark.parametrize("command", ["git commit -am x", "git commit -a -m x", "git commit --all"])
def test_commit_check_reads_tracked_changes_with_commit_all(repo, command):
    path, git = repo
    _put(path, "app/domain/x.py", "import re\n")
    _commit_raw(git, "app/domain/x.py")
    _put(path, "app/domain/x.py", "import re\n" + BAD_IMPORT)
    assert _bash(path, command) == "deny"
    assert _bash(path, "git commit -m x") is None  # not staged, not -a: not about to be committed


def test_commit_check_denies_staged_section_files(repo):
    path, git = repo
    _put(path, "sections/user/a.md", "x")
    git("add", "-f", "sections/user/a.md")
    proc = _run("guard_bash.py", {"cwd": str(path), "tool_input": {"command": "git commit -m x"}})
    assert _decision(proc) == "deny"
    assert "runtime-only learner state" in _reason(proc)


def test_commit_check_smooth_scroll_looks_at_added_lines_only(repo):
    path, git = repo
    smooth = "el.scrollTo({ behavior: 'smooth' })\n"
    _put(path, "frontend/old.tsx", smooth)
    _commit_raw(git, "frontend/old.tsx")
    _put(path, "frontend/old.tsx", smooth + "const a = 1\n")
    git("add", "frontend/old.tsx")
    assert _bash(path, "git commit -m x") is None
    _put(path, "frontend/new.tsx", smooth)
    git("add", "frontend/new.tsx")
    assert _bash(path, "git commit -m x") == "deny"


def test_commit_check_passes_clean_files_and_deletions(repo):
    path, git = repo
    _put(path, "app/domain/old.py", BAD_IMPORT)
    _commit_raw(git, "app/domain/old.py")
    git("rm", "-q", "app/domain/old.py")
    _put(path, "app/domain/x.py", "from app.domain.history import y\n")
    _put(path, "docs/x.md", BAD_IMPORT)
    git("add", "app/domain/x.py", "docs/x.md")
    assert _bash(path, "git commit -m x") is None


def test_commit_check_says_when_the_layer_check_did_not_run(repo, tmp_path_factory):
    path, git = repo
    rules = tmp_path_factory.mktemp("rules")
    _put(rules, "scripts/check_layers.py", "raise ImportError('broken')\n")
    _put(path, "app/domain/x.py", BAD_IMPORT)
    git("add", "app/domain/x.py")
    proc = _run(
        "guard_bash.py",
        {"cwd": str(path), "tool_input": {"command": "git commit -m x"}},
        CLAUDE_PROJECT_DIR=str(rules),
    )
    assert _decision(proc) is None
    context = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "The layer check didn't run on app/domain/x.py" in context


@pytest.mark.parametrize(
    "command, decision",
    [
        # The hook runs before the write does: the commit would land content it never saw.
        (
            f"printf '{BAD_IMPORT.strip()}\\n' >> app/domain/x.py && git add app/domain/x.py "
            "&& git commit -m x",
            "deny",
        ),
        ("ruff check --fix . && git commit -am x", "deny"),
        ("cd sub && git commit -m x", "deny"),
        ("git add a b && git commit -m x", None),
        ("git add a; git add b && git commit -m x", None),
        ("git add a >/dev/null && git commit -m x", None),
        ('git commit -m "printf x > y && z"', None),
        ("git commit -F msg.txt && git log -1", None),
        ("git status && git log --grep commit", None),
    ],
)
def test_commit_must_stand_alone_or_follow_git_add(repo, command, decision):
    proc = _run("guard_bash.py", {"cwd": str(repo[0]), "tool_input": {"command": command}})
    assert _decision(proc) == decision
    if decision:
        assert "then commit as its own command" in _reason(proc)


# ── guard_bash.py: shell writes to repo files (#76) ──────────────────────────


@pytest.fixture
def repo_with_files(repo):
    """The repo with a tracked t.txt, and ignored/ and sections/ in .gitignore."""
    path, git = repo
    _put(path, "t.txt", "a\n")
    _put(path, ".gitignore", "ignored/\nsections/\n")
    _commit_raw(git, "t.txt", ".gitignore")
    return path


@pytest.mark.parametrize(
    "command",
    [
        "echo x > t.txt",
        "echo x >> t.txt",
        "echo x >| t.txt",
        "echo x &> t.txt",
        "echo x &>> t.txt",
        "echo x >& t.txt",
        "cmd 2> t.txt",
        "echo x>t.txt",
        "(echo x) > t.txt",
        "ls; echo x > t.txt",
        "ls\necho x > t.txt",
        "X=1 echo x > t.txt",
        "echo x > sub/../t.txt",
        "echo x | tee t.txt",
        "echo x | tee -a t.txt",
        "tee new.txt < /dev/null",
        "sed -i 's/a/b/' t.txt",
        "sed -i.bak 's/a/b/' t.txt",
        "sed -i '' 's/a/b/' t.txt",
        "sed -Ei 's/a/b/' t.txt",
        "sed -e 's/a/b/' -i t.txt",
        "sed --in-place 's/a/b/' t.txt",
        "/usr/bin/sed -i 's/a/b/' t.txt",
        "perl -pi -e 's/a/b/' t.txt",
        "perl -i -pe 's/a/b/' t.txt",
        "cat > t.txt <<EOF\nhello\nEOF",
        "echo x > new.txt",  # untracked and not ignored: a repo file all the same
        "echo x > sections/u/a.md",  # ignored, but runtime state is never hand-written
    ],
)
def test_shell_write_to_a_repo_file_is_denied(repo_with_files, command):
    proc = _run("guard_bash.py", {"cwd": str(repo_with_files), "tool_input": {"command": command}})
    assert _decision(proc) == "deny"
    assert "Use the Edit or Write tool" in _reason(proc)


@pytest.mark.parametrize(
    "command",
    [
        # Targets outside the repo, fd redirects, ignored paths.
        "echo x > /tmp/x",
        "echo x > /private/tmp/claude-1/s/1/scratchpad/x",
        "echo x > /dev/null",
        "cmd > /dev/null 2>&1",
        "echo x >&2",
        "cmd 2>&-",
        "echo x > ignored/out.txt",
        "echo x | tee /tmp/x",
        "tee /tmp/x 2>/dev/null",
        "sed -i 's/a/b/' /tmp/x",
        "sed -i '' 's/a/b/' /tmp/x",
        "perl -pi -e 's/a/b/' /tmp/x",
        # Look-alikes: quoted text, heredoc bodies, reads, no -i.
        'echo "a > t.txt"',
        "echo 'x | tee t.txt'",
        "cat <<EOF\n> t.txt\ntee t.txt\nEOF",
        "cat <<'EOF' > /tmp/x\necho x > t.txt\nEOF",
        "cat <<-EOF >> /tmp/x\n\tsed -i s/a/b/ t.txt\n\tEOF",
        'git commit -m "use sed -i on t.txt, or > t.txt"',
        "grep '>' t.txt",
        "cat < t.txt",
        "cat <<< t.txt",
        "sed 's/a/b/' t.txt",
        "sed -n '1p' t.txt",
        "perl -ne 'print' t.txt",
        "cmp t.txt t.txt",
        # Expanded by the shell: can't be resolved here (the commit check still reads them).
        'echo x > "$OUT"',
        "echo x > ~/x",
    ],
)
def test_shell_write_allowed_targets_and_look_alikes(repo_with_files, command):
    assert _bash(repo_with_files, command) is None


# ── guard_edits.py ───────────────────────────────────────────────────────────


def _edit(rel, **tool_input):
    return _run("guard_edits.py", {"tool_input": {"file_path": str(ROOT / rel), **tool_input}})


@pytest.mark.parametrize(
    "rel, content, decision",
    [
        ("sections/user/a.md", "x", "deny"),
        ("app/domain/x.py", "from app.learning.domain.lesson_flow import y\n", "deny"),
        ("app/infra/x.py", "import app.learning.domain.lesson_flow\n", "deny"),
        ("app/learning/application/x.py", "from app.domain.history import y\n", None),
        ("app/api/x.py", "from app.learning.domain.lesson_flow import y\n", None),
        ("app/domain/x.py", "from fastapi import HTTPException\n", "deny"),
        (
            "app/learning/domain/x.py",
            "from app.learning.application.flow_orchestrator import y\n",
            "deny",
        ),
        ("app/learning/domain/x.py", "from app.domain.history import y\n", None),
        ("app/learning/application/x.py", "import app.infra.logging\n", "deny"),
        ("app/learning/application/x.py", "from app.identity.application import y\n", None),
        ("app/identity/domain/x.py", "from app.identity.infra import repo_consent\n", "deny"),
        ("frontend/components/x.tsx", "el.scrollTo({ behavior: 'smooth' })", "deny"),
        ("frontend/components/x.tsx", 'el.scrollTo({ behavior: "auto" })', None),
        ("docs/x.md", "hi", None),
    ],
)
def test_guard_edits_write(rel, content, decision):
    assert _decision(_edit(rel, content=content)) == decision


def test_guard_edits_edit_applies_to_existing_file():
    proc = _edit(
        "app/application/services.py",
        old_string="import",
        new_string="from app.api.schemas import Z\nimport",
    )
    assert _decision(proc) == "deny"


def test_guard_edits_denied_import_says_how_to_fix_it():
    proc = _edit("app/learning/domain/x.py", content="import app.application.ports\n")
    assert _decision(proc) == "deny"
    reason = json.loads(proc.stdout)["hookSpecificOutput"]["permissionDecisionReason"]
    assert "line 1: app.application.ports" in reason
    assert "Layer model" in reason
    assert "How to fix [domain-imports-domain]" in reason


@pytest.mark.parametrize(
    "check_layers",
    [
        "raise ImportError('broken')\n",
        "load_contracts = lambda root: []\n"
        "def bad_imports(*args):\n"
        "    raise ValueError('broken')\n",
    ],
    ids=["fails to load", "crashes while checking"],
)
def test_guard_edits_says_when_the_layer_check_did_not_run(tmp_path, monkeypatch, check_layers):
    """A hook that crashes blocks nothing, so a broken check must at least say so."""
    (tmp_path / "scripts").mkdir()
    (tmp_path / "scripts" / "check_layers.py").write_text(check_layers)
    monkeypatch.setattr(sys.modules[__name__], "ROOT", tmp_path)
    proc = _edit("app/domain/x.py", content="import app.infra.logging\n")
    assert _decision(proc) is None
    context = json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]
    assert "The layer check didn't run" in context
    assert "broken" in context


def test_guard_edits_prompt_model_change_adds_reminder():
    proc = _edit("prompts/x.md", old_string="a", new_string="model: claude-x")
    assert _decision(proc) is None
    assert "ConsentScreen" in json.loads(proc.stdout)["hookSpecificOutput"]["additionalContext"]


# ── stop_tests.py (Stop) ─────────────────────────────────────────────────────


@pytest.fixture
def gate(repo, tmp_path_factory):
    """Runs the Stop hook on the throwaway repo with a fake test command.

    The fake command records each target it runs in a file outside the repo, and fails while the
    `fail` flag file exists, so neither changes the tree the gate fingerprints.
    """
    path, git = repo
    side = tmp_path_factory.mktemp("gate")
    runs, fail = side / "runs.txt", side / "fail"
    cmd = f'echo "$STOP_GATE_TARGET" >> {runs}; echo "boom in $STOP_GATE_TARGET"; test ! -e {fail}'

    def stop(active=False):
        proc = _run(
            "stop_tests.py", {"cwd": str(path), "stop_hook_active": active}, STOP_GATE_CMD=cmd
        )
        assert proc.returncode == 0, proc.stderr
        return json.loads(proc.stdout) if proc.stdout.strip() else {}

    def ran():
        targets = runs.read_text().split() if runs.exists() else []
        runs.unlink(missing_ok=True)
        return targets

    return path, git, stop, ran, fail


def test_stop_gate_clean_tree_runs_nothing(gate):
    _, _, stop, ran, _ = gate
    assert stop() == {}
    assert ran() == []


def test_stop_gate_blocks_on_red_and_reuses_the_result(gate):
    path, _, stop, ran, fail = gate
    fail.touch()
    (path / "tests_x.py").write_text("x")  # untracked files count
    out = stop()
    assert out["decision"] == "block"
    assert "make test-backend failed" in out["reason"]
    assert "boom in test-backend" in out["reason"]
    assert ran() == ["test-backend"]
    # Same tree, agent tries to stop again without a change: cached failure, no rerun.
    assert stop(active=True)["decision"] == "block"
    assert ran() == []


def test_stop_gate_green_allows_and_is_not_rerun(gate):
    path, _, stop, ran, _ = gate
    (path / "a.py").write_text("x")
    assert stop() == {}
    assert ran() == ["test-backend"]
    assert stop() == {}
    assert ran() == []


def test_stop_gate_failing_target_reruns_until_green(gate):
    path, _, stop, ran, fail = gate
    fail.touch()
    (path / "a.py").write_text("x")
    assert stop()["decision"] == "block"
    fail.unlink()
    (path / "frontend").mkdir()
    (path / "frontend" / "b.ts").write_text("x")  # only frontend changed since, but backend was red
    assert stop(active=True) == {}
    assert ran() == ["test-backend", "test-backend", "test-frontend"]


@pytest.mark.parametrize(
    "rel, target",
    [
        ("frontend/x.ts", "test-frontend"),
        ("docs/x.md", "test-backend"),
        ("app/x.py", "test-backend"),
    ],
)
def test_stop_gate_scopes_the_target(gate, rel, target):
    path, _, stop, ran, _ = gate
    (path / rel).parent.mkdir(parents=True, exist_ok=True)
    (path / rel).write_text("x")
    stop()
    assert ran() == [target]


def test_stop_gate_ends_red_after_three_blocks(gate):
    path, _, stop, _, fail = gate
    fail.touch()
    (path / "a.py").write_text("x")
    assert [stop(active=i > 0).get("decision") for i in range(3)] == ["block"] * 3
    out = stop(active=True)
    assert "decision" not in out
    assert "still failing after 3 attempts; turn ended red" in out["systemMessage"]
    # Only the user sees a systemMessage: the log keeps a copy the agent can read.
    last = (path / ".git" / "claude-stop-gate.log").read_text().splitlines()[-1]
    assert "decision=allow-red" in last
    assert f"message={json.dumps(out['systemMessage'])}" in last


def test_stop_gate_new_turn_gets_its_tries_back(gate):
    """A turn that ended red doesn't leave the next turn with zero tries."""
    path, _, stop, _, fail = gate
    fail.touch()
    (path / "a.py").write_text("x")
    for i in range(4):
        stop(active=i > 0)  # 3 blocks, then ended red
    assert stop(active=False)["decision"] == "block"  # first stop of the next turn
    assert stop(active=True)["decision"] == "block"


def test_stop_gate_state_lives_in_the_git_dir_of_a_worktree(gate, tmp_path_factory):
    path, git, stop, _, _ = gate
    wt = tmp_path_factory.mktemp("wt") / "w"
    git("worktree", "add", "-q", str(wt))
    assert (wt / ".git").is_file()
    (wt / "a.py").write_text("x")
    proc = _run("stop_tests.py", {"cwd": str(wt)}, STOP_GATE_CMD="true")
    assert proc.returncode == 0, proc.stderr
    wt_git_dir = Path(
        subprocess.run(
            ["git", "-C", str(wt), "rev-parse", "--absolute-git-dir"],
            capture_output=True,
            text=True,
            check=True,
        ).stdout.strip()
    )
    assert (wt_git_dir / "claude-stop-gate.json").is_file()
    assert "result=pass decision=allow" in (wt_git_dir / "claude-stop-gate.log").read_text()
    assert not (path / ".git" / "claude-stop-gate.json").exists()


# ── ruff_edited.py (PostToolUse) ─────────────────────────────────────────────


def _ruff(project, rel, content):
    f = project / rel
    f.write_text(content)
    proc = _run(
        "ruff_edited.py",
        {"tool_input": {"file_path": str(f)}},
        CLAUDE_PROJECT_DIR=str(project),
    )
    assert proc.returncode == 0, proc.stderr
    return f, (json.loads(proc.stdout) if proc.stdout.strip() else {})


@pytest.mark.skipif(
    shutil.which("ruff") is None and shutil.which("uvx") is None, reason="needs ruff or uvx"
)
class TestRuffEdited:
    def test_clean_file_says_nothing(self, tmp_path):
        assert _ruff(tmp_path, "a.py", "x = 1\n")[1] == {}

    def test_formats_in_place(self, tmp_path):
        f, out = _ruff(tmp_path, "a.py", "x=[1,2]\n")
        assert out == {}
        assert f.read_text() == "x = [1, 2]\n"

    def test_unused_import_is_context_not_a_block(self, tmp_path):
        _, out = _ruff(tmp_path, "a.py", "import os\n")
        assert "decision" not in out
        assert "F401" in out["hookSpecificOutput"]["additionalContext"]

    def test_long_line_is_context_not_a_block(self, tmp_path):
        # Often fixed by the next edit of a multi-edit change; the Stop gate and CI still check it.
        (tmp_path / "pyproject.toml").write_text(
            '[tool.ruff]\nline-length = 20\n[tool.ruff.lint]\nselect = ["E", "F"]\n'
        )
        _, out = _ruff(tmp_path, "a.py", 'x = "a string longer than twenty"\n')
        assert "decision" not in out
        assert "E501" in out["hookSpecificOutput"]["additionalContext"]

    def test_other_violation_blocks(self, tmp_path):
        _, out = _ruff(tmp_path, "a.py", "import os\nprint(undefined_name)\n")
        assert out["decision"] == "block"
        assert "F821" in out["reason"]
        assert "F401" in out["reason"]

    def test_non_python_and_outside_repo_are_ignored(self, tmp_path, tmp_path_factory):
        assert _ruff(tmp_path, "a.md", "import os\n")[1] == {}
        outside = tmp_path_factory.mktemp("outside") / "b.py"
        outside.write_text("import os\n")
        proc = _run(
            "ruff_edited.py",
            {"tool_input": {"file_path": str(outside)}},
            CLAUDE_PROJECT_DIR=str(tmp_path),
        )
        assert proc.stdout == ""


# ── git pre-push hook ────────────────────────────────────────────────────────


def test_pre_push_runs_doc_ref_check_and_passes_on_this_tree():
    """The pre-push hook runs the doc-reference check (as CI does) and passes on a clean tree."""
    hook = ROOT / "scripts" / "git-hooks" / "pre-push"
    proc = subprocess.run(["sh", str(hook)], input="", capture_output=True, text=True, cwd=ROOT)
    assert proc.returncode == 0, proc.stderr
    assert "Doc references OK." in proc.stdout
