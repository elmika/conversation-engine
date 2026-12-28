"""Where the checks get the list of tracked files, and that an empty list is an error (#99).

While the host replaces the git index, git in a container can see an empty one, without an error.
So `make test-backend` passes the host's list in TRACKED_FILES, and no source may be empty.

Doesn't import scripts/lint.py: that needs .claude/hooks/, which the mutation image doesn't have.
"""

import io
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import check_doc_refs  # noqa: E402

pytestmark = pytest.mark.skipif(shutil.which("git") is None, reason="needs git")

EMPTY = "the index came back empty"


@pytest.fixture
def repo(tmp_path, monkeypatch) -> Path:
    """A git repo with nothing added, and no list from the host."""
    monkeypatch.delenv("TRACKED_FILES", raising=False)  # `make test-backend` sets it
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    return tmp_path


def _tracked(root: Path, *argv: str) -> list[str] | None:
    from tracked_files import tracked_files

    return tracked_files(list(argv), root)


def test_an_empty_index_names_itself(repo):
    with pytest.raises(SystemExit) as e:
        _tracked(repo)
    assert "git ls-files returned no files" in str(e.value.code)
    assert EMPTY in str(e.value.code)


def test_the_hosts_list_is_used_without_asking_git(repo, monkeypatch):
    monkeypatch.setenv("TRACKED_FILES", "a.py\ndocs/b c.md")
    assert _tracked(repo) == ["a.py", "docs/b c.md"]


def test_an_empty_list_from_the_host_does_not_fall_back_to_git(repo, monkeypatch):
    (repo / "a.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    monkeypatch.setenv("TRACKED_FILES", "")
    with pytest.raises(SystemExit) as e:
        _tracked(repo)
    assert "TRACKED_FILES has no files" in str(e.value.code)
    assert EMPTY in str(e.value.code)


def test_without_the_hosts_list_git_is_asked(repo):
    """CI, the pre-push hook, and pytest run directly."""
    (repo / "a.py").write_text("x = 1\n")
    (repo / "untracked.py").write_text("x = 1\n")
    subprocess.run(["git", "add", "a.py"], cwd=repo, check=True)
    assert _tracked(repo) == ["a.py"]


def test_stdin_comes_before_the_hosts_list(repo, monkeypatch):
    monkeypatch.setenv("TRACKED_FILES", "from_env.py")
    monkeypatch.setattr("sys.stdin", io.StringIO("from_stdin.py\n"))
    assert _tracked(repo, "--tracked-stdin") == ["from_stdin.py"]


def test_git_failing_is_left_to_the_caller(tmp_path, monkeypatch):
    monkeypatch.delenv("TRACKED_FILES", raising=False)
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(tmp_path.parent))
    assert _tracked(tmp_path) is None  # not a repo


@pytest.mark.parametrize("source", ["git", "host", "stdin"])
def test_the_doc_reference_check_does_not_pass_on_an_empty_list(repo, monkeypatch, source):
    """It used to scan nothing and print "Doc references OK."."""
    monkeypatch.setattr(check_doc_refs, "ROOT", repo)
    monkeypatch.setattr("sys.argv", ["check_doc_refs.py"])
    if source == "host":
        monkeypatch.setenv("TRACKED_FILES", "")
    if source == "stdin":
        monkeypatch.setattr("sys.argv", ["check_doc_refs.py", "--tracked-stdin"])
        monkeypatch.setattr("sys.stdin", io.StringIO(""))
    with pytest.raises(SystemExit) as e:
        check_doc_refs.main()
    assert EMPTY in str(e.value.code)
