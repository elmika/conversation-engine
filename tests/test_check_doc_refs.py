"""The doc-reference check scans only tracked files when it's given the tracked list.

`make lint` runs the check in the Docker image, which has no git: the host pipes `git ls-files`
in with --tracked-stdin. Without that list, an untracked agent worktree's stale references made
local lint red while CI stayed green.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

from check_doc_refs import broken_refs  # noqa: E402


def _repo(tmp_path: Path) -> Path:
    (tmp_path / "docs").mkdir()
    (tmp_path / "docs" / "real.md").write_text("# Real\n")
    (tmp_path / "CLAUDE.md").write_text("See docs/real.md.\n")
    # An untracked worktree copy pointing at a doc that no longer exists.
    stale = tmp_path / ".claude" / "worktrees" / "agent-x" / "docs"
    stale.mkdir(parents=True)
    (stale / "old.md").write_text("See docs/gone.md.\n")
    return tmp_path


def test_untracked_files_are_not_scanned(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    tracked = {root / "CLAUDE.md", root / "docs" / "real.md"}
    assert broken_refs(tracked, root=root) == []


def test_tracked_file_with_a_broken_reference_is_reported(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    (root / "docs" / "real.md").write_text("See docs/gone.md.\n")
    tracked = {root / "CLAUDE.md", root / "docs" / "real.md"}
    assert broken_refs(tracked, root=root) == ["docs/real.md:1: docs/gone.md does not exist"]


def test_reference_to_an_untracked_file_is_broken(tmp_path: Path) -> None:
    root = _repo(tmp_path)
    tracked = {root / "CLAUDE.md"}
    assert broken_refs(tracked, root=root) == ["CLAUDE.md:1: docs/real.md does not exist"]


# ── code paths (#86) ─────────────────────────────────────────────────────────


def _code_repo(tmp_path: Path, **files: str) -> tuple[Path, set[Path]]:
    real = ["app/learning/domain/setup_flow.py", "frontend/app/admin/page.tsx"]
    for rel in real:
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("")
    for rel, text in files.items():
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text(text)
    return tmp_path, {tmp_path / rel for rel in [*real, *files]}


def test_stale_app_path_in_a_doc_is_reported_with_file_and_line(tmp_path: Path) -> None:
    root, tracked = _code_repo(
        tmp_path, **{"docs/guide.md": "Intro.\nSee app/learning/setup_flow.py.\n"}
    )
    assert broken_refs(tracked, root=root) == [
        "docs/guide.md:2: app/learning/setup_flow.py does not exist"
    ]


def test_stale_path_in_a_frontend_comment_is_reported(tmp_path: Path) -> None:
    root, tracked = _code_repo(
        tmp_path, **{"frontend/components/X.tsx": "// mirrors app/domain/setup_flow.py\n"}
    )
    assert broken_refs(tracked, root=root) == [
        "frontend/components/X.tsx:1: app/domain/setup_flow.py does not exist"
    ]


def test_live_paths_pass_including_frontend_relative_ones(tmp_path: Path) -> None:
    text = "app/learning/domain/setup_flow.py, app/admin/page.tsx, snapshot.tsv in scripts/x.tsv\n"
    root, tracked = _code_repo(tmp_path, **{"docs/guide.md": text})
    assert broken_refs(tracked, root=root) == []


def test_history_files_may_name_old_paths(tmp_path: Path) -> None:
    root, tracked = _code_repo(
        tmp_path,
        **{
            "docs/adr/0011-layers.md": "Moves app/infra/persistence/repo_consent.py.\n",
            "docs/roadmap.md": "Done: app/domain/setup_flow.py.\n",
        },
    )
    assert broken_refs(tracked, root=root) == []
