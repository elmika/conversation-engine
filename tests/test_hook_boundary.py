"""A hook never executes a file the agent can edit: every import in .claude/hooks/*.py is the
standard library or another module in .claude/hooks/, and no hook changes sys.path.

.claude/hooks/ is protected from agent edits; scripts/ and app/ are not. Code a hook shares with
`make lint` or `make check-layers` lives in .claude/hooks/ and the script imports it from there
(lint_hints.py, layer_rules.py). Running the test suite or a make target (the Stop gate) is out
of scope: that is the gate's job, not a library it loads.
"""

import ast
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
HOOKS = ROOT / ".claude" / "hooks"

FIX = (
    "A hook must not execute a file the agent can edit. Move the shared code into "
    ".claude/hooks/ (as lint_hints.py and layer_rules.py are) and have the script import it "
    "from there, never the other way round."
)


def _is_sys_path(node: ast.AST) -> bool:
    return (
        isinstance(node, ast.Attribute)
        and node.attr == "path"
        and isinstance(node.value, ast.Name)
        and node.value.id == "sys"
    )


def boundary_breaks(source: str, local: set[str]) -> list[str]:
    """`line N: what` per import from outside the stdlib and `local`, and per sys.path change."""
    found = []
    for node in ast.walk(ast.parse(source)):
        names: list[str] = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom):
            names = ["." if node.level else (node.module or "")]
        for name in names:
            top = name.split(".")[0]
            if top not in sys.stdlib_module_names and top not in local and top != "__future__":
                found.append(f"line {node.lineno}: imports {name}")
        call = isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
        if call and _is_sys_path(node.func.value):
            found.append(f"line {node.lineno}: changes sys.path")
        if isinstance(node, (ast.Assign, ast.AugAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            if any(_is_sys_path(t) for t in targets):
                found.append(f"line {node.lineno}: changes sys.path")
    return found


def test_the_boundary_check():
    local = {"lint_hints"}
    assert boundary_breaks("import json\nfrom lint_hints import hints_for\n", local) == []
    assert boundary_breaks("import check_layers\n", local) == ["line 1: imports check_layers"]
    assert boundary_breaks("from app.x import y\n", local) == ["line 1: imports app.x"]
    assert boundary_breaks("import sys\nsys.path.insert(0, 'scripts')\n", local) == [
        "line 2: changes sys.path"
    ]
    assert boundary_breaks("import sys\nsys.path += ['scripts']\n", local) == [
        "line 2: changes sys.path"
    ]


def test_hooks_import_only_the_stdlib_and_each_other():
    local = {p.stem for p in HOOKS.glob("*.py")}
    found = []
    for hook in sorted(HOOKS.glob("*.py")):
        rel = hook.relative_to(ROOT).as_posix()
        found += [f"{rel} {b}" for b in boundary_breaks(hook.read_text(encoding="utf-8"), local)]
    assert not found, "\n".join([*found, "", FIX])
