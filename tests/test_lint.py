"""The size limits' fix-it hints and the file-length ratchet (scripts/lint.py, #92).

The hook tests live here rather than in tests/test_claude_hooks.py because that file is capped
at its current length (#91).
"""

import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"
sys.path.insert(0, str(ROOT / "scripts"))

from lint import file_length_problems, hints_for  # noqa: E402

LIMITS = {"max-lines": 5, "ceilings": {"big.py": {"lines": 8, "issue": 67}}}


def _tree(tmp_path: Path, **files: int) -> list[str]:
    for name, n in files.items():
        (tmp_path / name).write_text("x = 1\n" * n)
    return list(files)


def _problems(tmp_path: Path, **files: int) -> list[str]:
    return file_length_problems(_tree(tmp_path, **files), LIMITS, root=tmp_path)


def test_within_limit_and_at_ceiling_pass(tmp_path):
    assert _problems(tmp_path, **{"small.py": 5, "big.py": 8}) == []


def test_new_file_over_the_limit_fails_with_how_to_split(tmp_path):
    [msg] = _problems(tmp_path, **{"new.py": 6, "big.py": 8})
    assert msg.startswith("new.py: 6 lines, over the 5-line limit. Split it by responsibility")
    assert "Don't add a ceiling" in msg


def test_capped_file_growing_past_its_ceiling_fails(tmp_path):
    [msg] = _problems(tmp_path, **{"big.py": 9})
    assert "over its ceiling of 8 (#67)" in msg
    assert "Split the file, don't raise the ceiling." in msg


def test_capped_file_under_its_ceiling_fails_until_the_ceiling_comes_down(tmp_path):
    [msg] = _problems(tmp_path, **{"big.py": 7})
    assert "lower its ceiling to 7" in msg


def test_capped_file_back_within_the_limit_must_drop_its_ceiling(tmp_path):
    [msg] = _problems(tmp_path, **{"big.py": 5})
    assert "remove its ceiling" in msg


def test_ceiling_for_an_untracked_file_fails(tmp_path):
    [msg] = _problems(tmp_path, **{"small.py": 1})
    assert msg.startswith("big.py: has a ceiling but isn't a tracked file")


def test_non_python_files_are_not_measured(tmp_path):
    (tmp_path / "notes.md").write_text("x\n" * 50)
    assert (
        file_length_problems(["notes.md", *_tree(tmp_path, **{"big.py": 8})], LIMITS, root=tmp_path)
        == []
    )


def _tracked_files() -> list[str]:
    if shutil.which("git") is None:
        pytest.skip("needs git")
    from lint import _tracked

    error = None
    try:
        tracked = _tracked([])
    except SystemExit as e:  # git failed or listed no files: say so, not "every ceiling untracked"
        error = str(e.code)
    if error:
        pytest.fail(error, pytrace=False)
    return tracked


def test_the_tree_meets_its_limits():
    from lint import load_limits

    assert file_length_problems(_tracked_files(), load_limits()) == []


# ── every size-limit exception names its issue ───────────────────────────────

LIMIT_NOQA = re.compile(r"#\s*noqa:[^#\n]*\b(?:C901|PLR0913|PLR0915)\b(?P<rest>.*)")
ISSUE_REF = re.compile(r"#\s*#\d+")


def unreferenced_limit_noqas(path: str, text: str) -> list[str]:
    """`path:line` for each size-limit `# noqa` with no `# #<issue>` after it."""
    found = []
    for n, line in enumerate(text.splitlines(), 1):
        m = LIMIT_NOQA.search(line)
        if m and not ISSUE_REF.search(m["rest"]):
            found.append(f"{path}:{n}")
    return found


def test_the_limit_noqa_matcher():
    nq = "#" + " noqa:"  # split, so the tree scan below doesn't read these lines as exceptions
    assert unreferenced_limit_noqas("a.py", f"def f():  {nq} C901  # #67\n") == []
    assert unreferenced_limit_noqas("a.py", f"def f():  {nq} C901, PLR0915  # #67\n") == []
    assert unreferenced_limit_noqas("a.py", f"def f():  {nq} PLR0913\n") == ["a.py:1"]
    assert unreferenced_limit_noqas("a.py", f"x\ndef f():  {nq} C901  # later\n") == ["a.py:2"]
    assert unreferenced_limit_noqas("a.py", f"import x  {nq} E402\n") == []


def test_every_size_limit_exception_names_its_issue():
    found = []
    for rel in _tracked_files():
        if rel.endswith(".py") and (ROOT / rel).is_file():
            found += unreferenced_limit_noqas(rel, (ROOT / rel).read_text(encoding="utf-8"))
    assert not found, (
        "A `# noqa` for C901, PLR0913 or PLR0915 without an issue: "
        + ", ".join(found)
        + ". An exception to a size limit needs an issue and the user's sign-off; write it as "
        "`# noqa: <RULE>  # #<issue>`. Without both, fix the function instead (the hint in "
        "`make lint` says what shape to move to)."
    )


def test_an_empty_tracked_list_is_an_error_not_a_list_of_untracked_ceilings(monkeypatch):
    import io

    from lint import _tracked

    monkeypatch.setattr("sys.stdin", io.StringIO("\n"))
    with pytest.raises(SystemExit) as e:
        _tracked(["--tracked-stdin"])
    assert "--tracked-stdin got no files" in str(e.value.code)


def test_hints_name_the_shape_to_move_to_once_per_rule():
    out = "a.py:1:5: C901 `f` is too complex (11 > 10)\nb.py:2:5: C901 `g` is too complex\n"
    out += "c.py:3:5: PLR0913 Too many arguments in function definition (6 > 5)\n"
    hints = hints_for(out)
    assert len(hints) == 2
    assert hints[0].startswith("C901") and "dict lookup" in hints[0]
    assert hints[1].startswith("PLR0913") and "parameter object" in hints[1]
    assert hints_for("a.py:1:1: F821 Undefined name `x`") == []


# ── ruff_edited.py shows the hints on its block ──────────────────────────────

COMPLEX = "def f(a):\n" + "".join(f"    if a == {i}:\n        return {i}\n" for i in range(11))


def _edit(project: Path, hook_dir: Path) -> dict:
    (project / "pyproject.toml").write_text('[tool.ruff.lint]\nselect = ["C901"]\n')
    f = project / "a.py"
    f.write_text(COMPLEX)
    proc = subprocess.run(
        [sys.executable, str(hook_dir / "ruff_edited.py")],
        input=json.dumps({"tool_input": {"file_path": str(f)}}),
        capture_output=True,
        text=True,
        env={**os.environ, "CLAUDE_PROJECT_DIR": str(project)},
    )
    assert proc.returncode == 0, proc.stderr
    return json.loads(proc.stdout)


needs_ruff = pytest.mark.skipif(
    not HOOKS.is_dir() or (shutil.which("ruff") is None and shutil.which("uvx") is None),
    reason="needs .claude/hooks and ruff or uvx",
)


@needs_ruff
def test_hook_block_carries_the_fix_it_hint(tmp_path):
    out = _edit(tmp_path, HOOKS)
    assert out["decision"] == "block"
    assert "C901" in out["reason"] and "dict lookup" in out["reason"]


@needs_ruff
def test_hook_still_blocks_when_the_hints_cannot_load(tmp_path, tmp_path_factory):
    # A copy of the hook with no lint_hints.py beside it: the hint import fails, the block doesn't.
    lone = tmp_path_factory.mktemp("hooks")
    shutil.copy(HOOKS / "ruff_edited.py", lone)
    out = _edit(tmp_path, lone)
    assert out["decision"] == "block"
    assert "C901" in out["reason"] and "dict lookup" not in out["reason"]
