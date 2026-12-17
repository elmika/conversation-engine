#!/usr/bin/env python3
"""Check the architecture contracts (`make check-layers`, and a CI step).

Two checks, one source: the contracts in pyproject.toml under [tool.importlinter], which encode
ADR 0011 (docs/adr/0011-four-layers-each-with-its-own-rings.md).

1. Known folders: every Python file under app/ sits in a declared layer and, inside a layer with
   ring folders, in one of its rings.
2. The import-linter contracts, direct and indirect imports alike.

A failure prints what to do about it. The rules and their fix-it text live in
`.claude/hooks/layer_rules.py`, which the edit guard and the commit backstop also use; they sit
with the hooks because a hook must never execute a file the agent can edit.
"""

from __future__ import annotations

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent

sys.path.insert(0, str(ROOT / ".claude" / "hooks"))
from layer_rules import (  # noqa: E402
    _index_in,
    _matches,
    _module_name,
    fix_message,
    load_contracts,
)

# Labels for the `layers` contract's entries, highest first.
LAYER_NAMES = ("API edge", "Learning", "Identity", "Chat")

# Files that belong to no layer.
UNLAYERED = {"app/__init__.py", "app/settings.py"}


def layer_of(module: str, contracts: list[dict]) -> int | None:
    """Index into LAYER_NAMES (0 is the highest layer), or None if the module has no layer."""
    layers = next(c for c in contracts if c["id"] == "layers")
    return _index_in(module, layers, None)


def _outside_a_ring(module: str, contracts: list[dict]) -> bool:
    """True if `module` sits inside a container of a ring contract but in none of its rings."""
    for contract in contracts:
        if contract["type"] != "layers":
            continue
        for container in contract.get("containers") or []:
            inside = module != container and _matches(module, container)
            if inside and _index_in(module, contract, container) is None:
                return True
    return False


def unknown_files(root: Path, contracts: list[dict]) -> list[str]:
    """Python files under app/ in no declared layer, or in a layer but outside its rings."""
    files = (p.relative_to(root).as_posix() for p in sorted((root / "app").rglob("*.py")))
    return [
        f
        for f in files
        if f not in UNLAYERED
        and (
            layer_of(_module_name(f), contracts) is None
            or _outside_a_ring(_module_name(f), contracts)
        )
    ]


def folders_without_init(root: Path) -> list[str]:
    """Folders import-linter would silently skip, along with every import in them."""
    folders = {p.parent for p in (root / "app").rglob("*.py")}
    return sorted(
        f.relative_to(root).as_posix() for f in folders if not (f / "__init__.py").exists()
    )


def main(root: Path = ROOT) -> int:
    contracts = load_contracts(root)
    failed: list[str] = []

    unknown = unknown_files(root, contracts)
    if unknown:
        failed.append("known-folders")
        print("Files in no declared layer or ring:", *(f"  {f}" for f in unknown), sep="\n")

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
