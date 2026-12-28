"""Every hook in .claude/settings.json points to a file that exists, on its event and matcher.

A hook that isn't wired never runs and never fails: the tests of the hook itself stay green.
"""

import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parent.parent
SETTINGS = ROOT / ".claude" / "settings.json"

pytestmark = pytest.mark.skipif(
    not (ROOT / ".claude" / "hooks").is_dir(), reason=".claude/hooks not in this checkout"
)

EDIT_TOOLS = "Edit|Write|MultiEdit"

# script -> (event, matcher); None is an event without a matcher
EXPECTED = {
    "block-dangerous-git.sh": ("PreToolUse", "Bash"),
    "guard_bash.py": ("PreToolUse", "Bash"),
    "guard_edits.py": ("PreToolUse", EDIT_TOOLS),
    "ruff_edited.py": ("PostToolUse", EDIT_TOOLS),
    "record_edit.py": ("PostToolUse", EDIT_TOOLS),
    "stop_tests.py": ("Stop", None),
}

PATH_IN_COMMAND = re.compile(r'"\$CLAUDE_PROJECT_DIR"(/\S+)')


def _commands() -> list[tuple[str, str | None, str]]:
    """(event, matcher, command) for every hook command in settings.json."""
    hooks = json.loads(SETTINGS.read_text())["hooks"]
    return [
        (event, group.get("matcher"), hook["command"])
        for event, groups in hooks.items()
        for group in groups
        for hook in group["hooks"]
    ]


def _path(command: str) -> Path:
    match = PATH_IN_COMMAND.search(command)
    assert match, f"no $CLAUDE_PROJECT_DIR path in hook command: {command}"
    return ROOT / match.group(1).lstrip("/")


def test_every_hook_command_points_to_a_file_that_exists():
    missing = [cmd for _, _, cmd in _commands() if not _path(cmd).is_file()]
    assert not missing, f"hook commands pointing to no file: {missing}"


def test_a_hook_run_without_an_interpreter_is_executable():
    for _, _, cmd in _commands():
        path = _path(cmd)
        if cmd.startswith('"$CLAUDE_PROJECT_DIR"') and path.is_file():
            assert path.stat().st_mode & 0o111, f"{path.name} is run directly but isn't executable"


def test_each_hook_script_is_wired_to_its_event_and_matcher():
    wired: dict[str, list[tuple[str, str | None]]] = {}
    for event, matcher, cmd in _commands():
        wired.setdefault(_path(cmd).name, []).append((event, matcher))
    expected = {name: [where] for name, where in EXPECTED.items()}
    assert wired == expected
