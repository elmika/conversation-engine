#!/usr/bin/env python3
"""Check the architecture contracts (`make check-layers`, and a CI step).

Two checks, one source: the contracts in pyproject.toml under [tool.importlinter].

1. Known folders: every Python file under app/ sits in a declared layer.
2. The import-linter contracts, direct and indirect imports alike.

A failure prints what to do about it. `bad_imports` checks one file's text without import-linter
installed, for the edit hook, which runs on the host before the file is saved.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parent.parent

# Labels for the layers contract's entries, highest first.
LAYER_NAMES = ("API", "L2", "L1b", "L1a")

# Files that belong to no layer.
UNLAYERED = {"app/__init__.py", "app/application/__init__.py", "app/settings.py"}

LAYER_MODEL = """\
Layer model (a layer may import itself and the layers below it, never above):
  API  app/api/, app/main.py                          HTTP and wiring
  L2   app/learning/                                  the learning platform
         app/learning/domain/                         its pure rules: imports only app/domain/
  L1b  app/infra/, app/application/services.py        generic chat engine, with IO
  L1a  app/domain/, app/application/ports.py,         generic chat engine, pure
       app/application/use_cases.py"""

FIXES = {
    "layers": (
        "Move the code down to the layer that needs it, or declare a port (a Protocol) in "
        "app/application/ports.py, implement it in the higher layer and pass it in from app/api/."
    ),
    "pure-domain": (
        "Keep the rule in the domain and move the framework or IO call out: to app/infra/, or to "
        "the code that calls the domain. Pass values in, such as the current time or a file's "
        "text."
    ),
    "learning-domain": (
        "Let the calling code in app/learning/ load what the rule needs and pass it in as plain "
        "values. If the domain needs a rule from a sibling module, move that rule into "
        "app/learning/domain/."
    ),
    "known-folders": (
        "Move the file into the layer it belongs to. A new folder or a new file directly in "
        "app/application/ is a change to the layer model: ask first, then add it to the "
        "`layers` contract in pyproject.toml."
    ),
    "missing-init": (
        "Add an __init__.py with a one-line docstring. Without it, import-linter skips the folder "
        "and none of its imports are checked."
    ),
}


def load_contracts(root: Path = ROOT) -> list[dict]:
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["importlinter"]["contracts"]


def _matches(module: str, pattern: str) -> bool:
    """True if `module` is `pattern` or sits under it. `*` stands for one path segment."""
    regex = re.escape(pattern).replace(r"\*", r"[^.]+")
    return re.fullmatch(rf"{regex}(\..+)?", module) is not None


def layer_of(module: str, contracts: list[dict]) -> int | None:
    """Index into LAYER_NAMES (0 is the highest layer), or None if the module has no layer."""
    layers = next(c for c in contracts if c["id"] == "layers")["layers"]
    for index, entry in enumerate(layers):
        if any(_matches(module, m.strip()) for m in entry.split(":")):
            return index
    return None


def _module_name(rel: str) -> str:
    return rel.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


def unknown_files(root: Path, contracts: list[dict]) -> list[str]:
    """Python files under app/ that sit in no declared layer."""
    files = (p.relative_to(root).as_posix() for p in sorted((root / "app").rglob("*.py")))
    return [f for f in files if f not in UNLAYERED and layer_of(_module_name(f), contracts) is None]


def folders_without_init(root: Path) -> list[str]:
    """Folders import-linter would silently skip, along with every import in them."""
    folders = {p.parent for p in (root / "app").rglob("*.py")}
    return sorted(
        f.relative_to(root).as_posix() for f in folders if not (f / "__init__.py").exists()
    )


def _imports(source: str, rel: str) -> list[tuple[int, list[str]]]:
    """(line, candidate modules) per imported name, most specific candidate first."""
    package = rel.split("/")[:-1]
    found: list[tuple[int, list[str]]] = []
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            found += [(node.lineno, [alias.name]) for alias in node.names]
        elif isinstance(node, ast.ImportFrom):
            base = package[: len(package) - node.level + 1] if node.level else []
            module = ".".join([*base, *([node.module] if node.module else [])])
            found += [(node.lineno, [f"{module}.{a.name}", module]) for a in node.names]
    return found


def bad_imports(rel: str, source: str, contracts: list[dict]) -> list[tuple[int, str, str]]:
    """(line, module, contract id) for each direct import in `source` that breaks a contract."""
    try:
        imports = _imports(source, rel)
    except SyntaxError:
        return []
    importer = _module_name(rel)
    own_layer = layer_of(importer, contracts)
    bad: list[tuple[int, str, str]] = []
    for line, candidates in imports:
        for contract in contracts:
            if contract["type"] == "layers":
                layers = [layer_of(m, contracts) for m in candidates]
                hit = next((i for i, n in enumerate(layers) if n is not None), None)
                if own_layer is not None and hit is not None and layers[hit] < own_layer:
                    bad.append((line, candidates[hit], contract["id"]))
                continue
            sources = [s for s in contract["source_modules"] if _matches(importer, s)]
            if not sources or any(_matches(m, s) for m in candidates for s in sources):
                continue
            hit = next(
                (
                    m
                    for m in candidates
                    if any(_matches(m, f) for f in contract["forbidden_modules"])
                ),
                None,
            )
            if hit:
                bad.append((line, hit, contract["id"]))
    return sorted(set(bad))


def fix_message(contract_ids: list[str]) -> str:
    return "\n\n".join([LAYER_MODEL, *(f"How to fix [{i}]: {FIXES[i]}" for i in contract_ids)])


def main(root: Path = ROOT) -> int:
    contracts = load_contracts(root)
    failed: list[str] = []

    unknown = unknown_files(root, contracts)
    if unknown:
        failed.append("known-folders")
        print("Files in no declared layer:", *(f"  {f}" for f in unknown), sep="\n")

    skipped = folders_without_init(root)
    if skipped:
        failed.append("missing-init")
        print("Folders without an __init__.py:", *(f"  {f}/" for f in skipped), sep="\n")

    for contract in contracts:
        proc = subprocess.run(
            ["lint-imports", "--no-cache", "--contract", contract["id"]],
            cwd=root,
            capture_output=True,
            text=True,
        )
        if proc.returncode:
            failed.append(contract["id"])
            # Skip the banner; keep the broken contract and its import chains.
            _, _, details = proc.stdout.partition("Broken contracts")
            print(f"\nBroken contract: {contract['name']}", details or proc.stdout + proc.stderr)

    if failed:
        print(f"\n{fix_message(failed)}")
        return 1
    print(f"Layers OK: {len(contracts)} contracts kept, every file in app/ sits in a known folder.")
    return 0


if __name__ == "__main__":
    sys.exit(main(Path(sys.argv[1]).resolve() if len(sys.argv) > 1 else ROOT))
