"""The layer rules: the contracts in pyproject.toml read as data, plus what to do about a break.

Two users, one source. The edit guard and the commit backstop (through content_rules.py) check one
file's imports with `bad_imports`, without import-linter installed. `make check-layers` and CI
(scripts/check_layers.py) run import-linter on the whole tree and print the same fix-it text.

It lives with the hooks because a hook must never execute a file the agent can edit:
scripts/check_layers.py imports from here, never the other way round.

The contracts encode ADR 0011 (docs/adr/0011-four-layers-each-with-its-own-rings.md).
"""

from __future__ import annotations

import ast
import re
from pathlib import Path

import tomllib

ROOT = Path(__file__).resolve().parents[2]

LAYER_MODEL = """\
Layer model (ADR 0011). Four layers, lowest last; a layer may import itself and the layers below
it, never the ones above:
  API edge  app/api/, app/main.py         HTTP; adapters are wired only in app/main.py and
                                          app/api/dependencies.py
  Learning  app/learning/                 Learner, Course, Session, Setup, Tutor Engines
  Identity  app/identity/                 the User behind an owner id, and their Consents
  Chat      app/domain/, app/application/, app/infra/
                                          anonymous conversations, prompts, model calls
  (School: not built.)
Each layer has the same rings, inner to outer: domain (pure rules, no framework, no IO),
application (ports, use cases, services that orchestrate), infra (adapters). A ring never imports
an outer ring. Code that only drives ports, with no framework, database, file or network access of
its own, is application; code that touches one of those directly is infra.
Across layers: import a lower layer's domain and application, never its infra. A domain ring
imports only domain rings."""

_LOWER_INFRA = (
    "Import the lower layer's application ring instead (a port or a service). If you need its "
    "concrete adapter, take the port as a parameter and wire the adapter in app/main.py or a "
    "Depends provider in app/api/dependencies.py."
)

FIXES = {
    "layers": (
        "Move the code down to the layer that needs it, or declare a port (a Protocol) in the "
        "lower layer's application ring (Chat's is app/application/ports.py) with a simple "
        "default there, implement it in the higher layer, and wire it in app/main.py or "
        "app/api/dependencies.py."
    ),
    "rings": (
        "Move the code to the ring it belongs in, or invert the import: declare a port (a "
        "Protocol) in <layer>/application/, implement it in <layer>/infra/ and pass it in from "
        "the edge. Pure rules go to <layer>/domain/ and take values, never adapters."
    ),
    "chat-rings": (
        "Same rule in Chat, whose rings are app/domain/, app/application/ and app/infra/: declare "
        "a port in app/application/ports.py, implement it in app/infra/, wire it in app/main.py or "
        "app/api/dependencies.py."
    ),
    "route-infra": (
        "Call an application service instead. If the route needs an adapter, add a Depends "
        "provider in app/api/dependencies.py that builds it, and take the service as a parameter."
    ),
    "learning-lower-infra": _LOWER_INFRA,
    "identity-lower-infra": _LOWER_INFRA,
    "pure-domain": (
        "Keep the rule in the domain ring and move the framework or IO call out: to the layer's "
        "infra ring, or to the code that calls the domain. Pass values in, such as the current "
        "time or a file's text."
    ),
    "domain-imports-domain": (
        "Let the calling code in the application ring load what the rule needs and pass it in as "
        "plain values. If the rule needs another rule, import it from a domain ring (its own "
        "layer's or a lower one's), or move that rule into one."
    ),
    "known-folders": (
        "Move the file into the layer it belongs to and, in app/identity/ or app/learning/, into a "
        "ring: domain/, application/ or infra/. A new layer or a new ring is a change to the layer "
        "model (ADR 0011): ask first, then add it to the contracts in pyproject.toml."
    ),
    "missing-init": (
        "Add an __init__.py with a one-line docstring. Without it, import-linter skips the folder "
        "and none of its imports are checked."
    ),
}


def load_contracts(root: Path = ROOT) -> list[dict]:
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["importlinter"]["contracts"]


def _regex(pattern: str) -> str:
    """import-linter's wildcards: `*` stands for one path segment, `**` for one or more."""
    escaped = re.escape(pattern).replace(r"\*\*", "\0").replace(r"\*", r"[^.]+")
    return escaped.replace("\0", r"[^.]+(?:\.[^.]+)*")


def _matches(module: str, pattern: str) -> bool:
    """True if `module` is `pattern` or sits under it."""
    return re.fullmatch(rf"{_regex(pattern)}(\..+)?", module) is not None


def _ignored(importer: str, candidates: list[str], contract: dict) -> bool:
    """True if the import is one of the contract's `ignore_imports` ("importer -> imported")."""
    for entry in contract.get("ignore_imports", []):
        left, _, right = (part.strip() for part in entry.partition("->"))
        if re.fullmatch(_regex(left), importer) and any(
            re.fullmatch(_regex(right), m) for m in candidates
        ):
            return True
    return False


def _index_in(module: str, contract: dict, container: str | None) -> int | None:
    """Index of `module`'s entry in a layers contract (0 is the highest), or None.

    `container` prefixes each entry, as import-linter does for `containers`. "(name)" marks an
    optional layer: it may not exist yet, but it still has its place in the order.
    """
    for index, entry in enumerate(contract["layers"]):
        for tail in entry.split(":"):
            tail = tail.strip().removeprefix("(").removesuffix(")")
            if _matches(module, f"{container}.{tail}" if container else tail):
                return index
    return None


def _positions(module: str, contract: dict) -> list[tuple[str | None, int]]:
    """(container, index) for each place `module` sits in a layers contract."""
    found = []
    for container in contract.get("containers") or [None]:
        index = _index_in(module, contract, container)
        if index is not None:
            found.append((container, index))
    return found


def _module_name(rel: str) -> str:
    return rel.removesuffix(".py").removesuffix("/__init__").replace("/", ".")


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
    bad: list[tuple[int, str, str]] = []
    for line, candidates in imports:
        for contract in contracts:
            if _ignored(importer, candidates, contract):
                continue
            if contract["type"] == "layers":
                for container, own in _positions(importer, contract):
                    layers = [_index_in(m, contract, container) for m in candidates]
                    hit = next((i for i, n in enumerate(layers) if n is not None), None)
                    if hit is not None and layers[hit] < own:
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
