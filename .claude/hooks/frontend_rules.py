"""Frontend rules for the edit hook and the commit backstop (BR-3), through content_rules.check().

ESLint (`frontend/eslint.config.mjs`, run by `make lint` and CI) is the full check. This module
catches two of its rules, and the file-length limit, the moment an agent writes a file:

- **api-import:** a component or page (`frontend/components/**`, `frontend/app/**` except
  `frontend/app/api/**`) doesn't import `@/lib/api-client` or a BFF route under `app/api/`, and
  doesn't call `fetch(` or use `window.fetch` / `globalThis.fetch`. The files listed in
  `frontend/lint-exemptions.json` are exempt, as they are for ESLint.
- **Length:** a tracked frontend .ts/.tsx file has at most `frontend-max-lines` lines, or its
  ceiling in `[tool.lint-limits.ceilings]` (pyproject.toml), as `scripts/lint.py` checks.

Function size, complexity and nesting are left to ESLint: they need a TypeScript parser, and
Python has none here. The import and `fetch(` checks are regexes, so they are a little stricter
than ESLint: a `fetch(` inside a comment or string is denied here too.

Hooks never import `scripts/`: the length rule reads the same table lint.py does, not its code.
"""

import json
import re
from pathlib import Path, PurePosixPath

import tomllib

SUFFIXES = (".ts", ".tsx")
EXEMPTIONS = "frontend/lint-exemptions.json"
API_MESSAGE = (
    "Components don't call the API: go through a hook in hooks/ (TanStack Query) and the BFF."
)

# Module specifiers after `from`, `import` or `import(`.
_SPECIFIER = re.compile(r"""\b(?:from|import)\s*\(?\s*["']([^"']+)["']""")
# A call to the global fetch: not `x.fetch(`, `refetch(` or `prefetch(`.
_FETCH = re.compile(r"(?<![\w.$])fetch\s*\(")
# The same fetch through the global object, called or not (ESLint's no-restricted-properties).
_GLOBAL_FETCH = re.compile(r"(?<![\w.$])(window|globalThis)\s*\.\s*fetch\b")


def _forbidden(specifier: str) -> bool:
    """The same specifiers the ESLint pattern group restricts."""
    path = specifier.split("?")[0]
    if path == "@/lib/api-client" or path.startswith("@/app/api/"):
        return True
    relative = path.startswith(".")
    return relative and (path.endswith("/lib/api-client") or "/app/api/" in path)


def _is_component(rel: str) -> bool:
    parts = PurePosixPath(rel).parts
    if len(parts) < 3 or parts[0] != "frontend" or not rel.endswith(SUFFIXES):
        return False
    if parts[1] == "components":
        return True
    return parts[1] == "app" and parts[2] != "api"


def load_api_exemptions(root: Path) -> set[str]:
    """The exempt files, repo-relative (the json lists them relative to frontend/)."""
    data = json.loads((root / EXEMPTIONS).read_text(encoding="utf-8"))
    return {f"frontend/{entry}" for entry in data["api-import"]}


def api_hits(rel: str, text: str, exempt: set[str]) -> list[tuple[int, str]]:
    """(line, what) for each forbidden import or fetch call in a non-exempt component or page."""
    if not _is_component(rel) or rel in exempt:
        return []
    hits = []
    for n, line in enumerate(text.splitlines(), start=1):
        hits += [(n, f"import {s}") for s in _SPECIFIER.findall(line) if _forbidden(s)]
        if _FETCH.search(line):
            hits.append((n, "fetch("))
        hits += [(n, f"{obj}.fetch") for obj in _GLOBAL_FETCH.findall(line)]
    return hits


def load_length_limits(root: Path) -> tuple[int, dict]:
    with (root / "pyproject.toml").open("rb") as f:
        limits = tomllib.load(f)["tool"]["lint-limits"]
    return limits["frontend-max-lines"], limits.get("ceilings", {})


def length_problem(rel: str, text: str, limit: int, ceilings: dict) -> str | None:
    if not (rel.startswith("frontend/") and rel.endswith(SUFFIXES)):
        return None
    n = len(text.splitlines())
    ceiling = ceilings.get(rel)
    if ceiling is None and n > limit:
        return (
            f"{rel} would have {n} lines, over the {limit}-line frontend limit. Split it by "
            "responsibility: move each component, hook or group of helpers into its own file. "
            "Don't add a ceiling: that needs an issue and the user's sign-off."
        )
    if ceiling is not None and n > ceiling["lines"]:
        return (
            f"{rel} would have {n} lines, over its ceiling of {ceiling['lines']} "
            f"(#{ceiling['issue']}). Move what you added into a new file; don't raise the ceiling."
        )
    return None


def check(root: Path, rel: str, text: str) -> str | None:
    """The reason `rel` breaks a frontend rule, or None. Raises if the config can't be read."""
    hits = api_hits(rel, text, load_api_exemptions(root))
    if hits:
        where = ", ".join(f"line {n}: {what}" for n, what in hits)
        return f"Frontend import rule: {rel} ({where}). {API_MESSAGE}"
    limit, ceilings = load_length_limits(root)
    return length_problem(rel, text, limit, ceilings)
