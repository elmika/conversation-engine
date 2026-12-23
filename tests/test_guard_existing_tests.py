"""guard_edits.py asks the user before an edit to a test that is already in HEAD (issue #127).

CLAUDE.md makes editing an existing test Tier 1: a red test may mean the app is wrong, and an agent
that edits the test instead hides it. Every edit asks, added lines included. A new test file
doesn't. A headless run has nobody to ask.
"""

import importlib.util
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

HOOKS = Path(__file__).resolve().parent.parent / ".claude" / "hooks"

pytestmark = pytest.mark.skipif(not HOOKS.is_dir(), reason=".claude/hooks not in this checkout")

OLD = "line one\n"
EXISTING_TESTS = [
    "tests/test_consent.py",
    "tests/conftest.py",
    "frontend/e2e/x.spec.ts",
    "frontend/e2e/support/seed.ts",
    "frontend/tests/setup.ts",
    "frontend/tests/mocks/server.ts",
    "frontend/tests/x.test.tsx",
    "frontend/lib/x.test.ts",
    "frontend/app/[id]/page.test.tsx",
]
OTHER_FILES = ["docs/x.md", "docs/tests/x.md", "app/x.py", "frontend/vitest.config.ts"]
CONFIG = {
    "pyproject.toml": "[tool.lint-limits]\nfrontend-max-lines = 100\n",
    "frontend/lint-exemptions.json": '{"api-import": []}',
}

PAYLOADS = {
    "Edit adds a line": {"old_string": "line one", "new_string": "line one\nline two"},
    "Edit removes a line": {"old_string": "line one\n", "new_string": ""},
    "Write": {"content": "line one\nline two\n"},
    "MultiEdit": {"edits": [{"old_string": "line one", "new_string": "line 1"}]},
}


def _put(root: Path, rel: str, text: str = OLD) -> None:
    path = root / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text)


def _git(root: Path, *args: str) -> None:
    subprocess.run(["git", "-C", str(root), *args], check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    """A throwaway git repo with every path above in HEAD, plus the frontend rules' config."""
    for rel in EXISTING_TESTS + OTHER_FILES:
        _put(tmp_path, rel)
    for rel, text in CONFIG.items():
        _put(tmp_path, rel, text)
    _git(tmp_path, "init", "-q", "-b", "feature")
    _git(tmp_path, "add", "-A")
    _git(tmp_path, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "init")
    return tmp_path


def _edit(root: Path, rel: str, **tool_input) -> dict:
    """What the hook answers for this edit; {} when it says nothing."""
    proc = subprocess.run(
        [sys.executable, str(HOOKS / "guard_edits.py")],
        input=json.dumps({"tool_input": {"file_path": str(root / rel), **tool_input}}),
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(root)},
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)["hookSpecificOutput"] if proc.stdout.strip() else {}


@pytest.mark.parametrize("rel", EXISTING_TESTS)
def test_an_edit_to_an_existing_test_asks_and_names_the_file(repo, rel):
    answer = _edit(repo, rel, **PAYLOADS["Edit adds a line"])
    assert answer.get("permissionDecision") == "ask"
    assert rel in answer["permissionDecisionReason"]


@pytest.mark.parametrize("payload", PAYLOADS.values(), ids=PAYLOADS.keys())
def test_every_kind_of_edit_asks(repo, payload):
    assert _edit(repo, "tests/test_consent.py", **payload).get("permissionDecision") == "ask"


@pytest.mark.parametrize("rel", OTHER_FILES)
def test_a_file_that_is_not_a_test_does_not_ask(repo, rel):
    # Not `== {}`: the repo has no layer contracts, so app/x.py gets a "didn't run" context.
    assert "permissionDecision" not in _edit(repo, rel, **PAYLOADS["Edit adds a line"])


@pytest.mark.parametrize("rel", ["tests/test_new.py", "frontend/e2e/new.spec.ts"])
@pytest.mark.parametrize("on_disk", [False, True], ids=["not written yet", "written, not in HEAD"])
def test_a_new_test_file_does_not_ask(repo, rel, on_disk):
    if on_disk:
        _put(repo, rel)
    assert _edit(repo, rel, **PAYLOADS["Write"]) == {}


def test_a_content_rule_break_in_an_existing_test_is_still_denied(repo):
    answer = _edit(repo, "frontend/e2e/x.spec.ts", content="el.scrollTo({ behavior: 'smooth' })")
    assert answer.get("permissionDecision") == "deny"


def test_it_still_asks_when_the_frontend_rules_crash(repo):
    (repo / "frontend/lint-exemptions.json").unlink()
    answer = _edit(repo, "frontend/e2e/x.spec.ts", **PAYLOADS["Edit adds a line"])
    assert answer.get("permissionDecision") == "ask"
    assert "The frontend check didn't run" in answer["additionalContext"]


@pytest.mark.parametrize("git_init", [False, True], ids=["not a git repo", "no commit yet"])
def test_without_a_readable_head_a_test_on_disk_asks_and_says_why(tmp_path, git_init):
    if git_init:
        _git(tmp_path, "init", "-q")
    _put(tmp_path, "tests/test_consent.py")
    answer = _edit(tmp_path, "tests/test_consent.py", **PAYLOADS["Edit adds a line"])
    assert answer.get("permissionDecision") == "ask"
    assert "HEAD couldn't be read" in answer["permissionDecisionReason"]
    assert _edit(tmp_path, "tests/test_new.py", **PAYLOADS["Write"]) == {}


# ── A differently cased path (macOS ignores case, the test container doesn't) ──


def _on_disk(path: Path) -> Path:
    """disk_path.on_disk, loaded by file: guard_edits.py reads stdin, so it can't be imported."""
    spec = importlib.util.spec_from_file_location("disk_path", HOOKS / "disk_path.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.on_disk(path)


@pytest.mark.parametrize(
    ("asked", "real"),
    [
        ("Tests/test_consent.py", "tests/test_consent.py"),
        ("tests/TEST_Consent.py", "tests/test_consent.py"),
        ("App/x.py", "app/x.py"),
        ("FrontEnd/App/[ID]/page.test.tsx", "frontend/app/[id]/page.test.tsx"),
        ("tests/test_consent.py", "tests/test_consent.py"),
        ("Tests/test_New.py", "tests/test_New.py"),
        ("Tests/New/test_New.py", "tests/New/test_New.py"),
        ("Other/New.py", "Other/New.py"),
    ],
)
def test_a_path_gets_its_on_disk_spelling_and_a_new_part_keeps_its_own(repo, asked, real):
    # as_posix: on a case-insensitive disk, comparing strings is what tells the spellings apart.
    assert _on_disk(repo / asked).as_posix() == (repo / real).as_posix()


def test_the_folders_above_the_repo_get_their_on_disk_spelling_too(tmp_path):
    _put(tmp_path, "Repo/tests/x.py")
    asked = tmp_path / "rEPO/Tests/x.py"
    assert _on_disk(asked).as_posix() == (tmp_path / "Repo/tests/x.py").as_posix()


def test_an_exact_match_wins_over_another_spelling(repo, monkeypatch):
    # Only a case-sensitive disk can hold both, so the folder listing is faked.
    monkeypatch.setattr(os, "listdir", lambda _: ["TESTS", "Tests", "tests"])
    assert _on_disk(Path("/Tests")).as_posix() == "/Tests"


def test_a_folder_that_cannot_be_listed_keeps_the_spelling(monkeypatch):
    def refuse(_):
        raise PermissionError

    monkeypatch.setattr(os, "listdir", refuse)
    assert _on_disk(Path("/Some/File.py")).as_posix() == "/Some/File.py"


def test_a_differently_cased_existing_test_asks_and_names_the_real_file(repo):
    answer = _edit(repo, "Tests/test_consent.py", **PAYLOADS["Edit adds a line"])
    assert answer.get("permissionDecision") == "ask"
    assert "tests/test_consent.py" in answer["permissionDecisionReason"]


def test_a_differently_cased_sections_path_is_denied(repo):
    _put(repo, "sections/user/a.md")
    assert _edit(repo, "Sections/user/a.md", content="x").get("permissionDecision") == "deny"
