"""The type-ignore ratchet (scripts/typecheck.py, #97). mypy itself runs in `make typecheck`."""

import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import typecheck  # noqa: E402

IGNORES = {"src/old.py": {"ignores": 2, "issue": 147}}
IGNORE = "x = 1  # type: ignore[arg-type]  # #147\n"


def _problems(tmp_path: Path, files: dict[str, str], ignores: dict = IGNORES) -> list[str]:
    for rel, source in files.items():
        (tmp_path / rel).parent.mkdir(exist_ok=True)
        (tmp_path / rel).write_text(source)
    return typecheck.ignore_problems(list(files), ["src"], ignores, root=tmp_path)


def test_a_file_at_its_count_passes(tmp_path):
    assert _problems(tmp_path, {"src/old.py": IGNORE * 2, "src/clean.py": "x = 1\n"}) == []


def test_a_file_over_its_count_fails(tmp_path):
    [msg] = _problems(tmp_path, {"src/old.py": IGNORE * 3})
    assert msg.startswith("src/old.py: 3 type ignores, over its count of 2 (#147)")
    assert "Fix the type, don't raise the count." in msg


def test_a_second_code_on_an_existing_ignore_counts(tmp_path):
    both = "x = 1  # type: ignore[arg-type, union-attr]  # #147\n"
    [msg] = _problems(tmp_path, {"src/old.py": IGNORE + both})
    assert "3 type ignores, over its count of 2" in msg


def test_a_file_under_its_count_fails_until_the_count_comes_down(tmp_path):
    [msg] = _problems(tmp_path, {"src/old.py": IGNORE})
    assert "under its count of 2 (#147): lower to 1" in msg


def test_a_file_with_no_ignores_left_must_drop_its_entry(tmp_path):
    [msg] = _problems(tmp_path, {"src/old.py": "x = 1\n"})
    assert msg.startswith("src/old.py: no type ignores left: remove its entry")


def test_an_entry_for_an_untracked_file_fails(tmp_path):
    [msg] = _problems(tmp_path, {"src/clean.py": "x = 1\n"})
    assert msg.startswith("src/old.py: has an entry but isn't a tracked .py file")


def test_an_ignore_in_a_file_with_no_entry_fails(tmp_path):
    [msg] = _problems(tmp_path, {"src/new.py": IGNORE}, ignores={})
    assert msg.startswith("src/new.py: 1 type ignore(s), and the file has no entry")
    assert "Don't add an entry" in msg


def test_a_file_outside_the_checked_trees_is_left_alone(tmp_path):
    assert _problems(tmp_path, {"other/a.py": IGNORE}, ignores={}) == []


@pytest.mark.parametrize(
    "comment",
    [
        "# type: ignore",
        "# type: ignore  # #147",
        "# type: ignore[]  # #147",
        "# type: ignore[arg-type]",
        "# type: ignore[arg-type]  # later",
        "# noqa: E501  # type: ignore[arg-type]",
        "#type:ignore[arg-type]",
    ],
)
def test_an_ignore_without_a_code_or_an_issue_fails(tmp_path, comment):
    entry = {"src/a.py": {"ignores": 1, "issue": 147}}
    [msg] = _problems(tmp_path, {"src/a.py": f"x = 1  {comment}\n"}, ignores=entry)
    assert msg.startswith("src/a.py:1: an ignore names its error code and its issue")


@pytest.mark.parametrize("comment", ["# mypy: ignore-errors", "#mypy: disable-error-code=misc"])
def test_a_mypy_settings_comment_fails(tmp_path, comment):
    [msg] = _problems(tmp_path, {"src/a.py": f"{comment}\nx = 1\n"}, ignores={})
    assert msg.startswith("src/a.py:1: a mypy settings comment can switch off the whole file")


def test_the_words_inside_a_string_do_not_count(tmp_path):
    source = '"""Doc.\n# type: ignore\n# mypy: ignore-errors\n"""\nx = "# type: ignore[misc]"\n'
    assert _problems(tmp_path, {"src/a.py": source}, ignores={}) == []


def test_a_file_that_is_not_python_is_reported(tmp_path):
    [msg] = _problems(tmp_path, {"src/a.py": 'x = """\n'}, ignores={})
    assert msg.startswith("src/a.py: can't be read as Python")


@pytest.mark.parametrize(("mypy_exit", "expected"), [(0, 0), (1, 1)])
def test_a_red_mypy_fails_the_run_and_the_count_still_runs(
    monkeypatch, capsys, mypy_exit, expected
):
    monkeypatch.setattr(typecheck, "tracked_files", lambda argv, root: ["a.py"])
    monkeypatch.setattr(typecheck, "load_config", lambda: (["src"], {}))
    done = subprocess.CompletedProcess([], mypy_exit)
    monkeypatch.setattr(typecheck.subprocess, "run", lambda *a, **k: done)
    assert typecheck.main([]) == expected
    assert "Type ignores OK." in capsys.readouterr().out


def test_the_tree_matches_its_counts():
    if shutil.which("git") is None:
        pytest.skip("needs git")
    tracked = typecheck.tracked_files([], ROOT)
    if tracked is None:
        pytest.skip("needs the git repo (the mutation image has none)")
    trees, ignores = typecheck.load_config()
    assert typecheck.ignore_problems(tracked, trees, ignores) == []
