"""The route contract (`route-infra` in pyproject.toml) only ever gets stricter.

Routes stay thin (ADR 0011): a route calls an application service and never touches an adapter.
The imports routes had when the contract came in are its `ignore_imports`. These tests stop that
list growing, keep every route file under the contract, and check that the edit guard reads the
list the way import-linter does.
"""

import ast
import importlib.util
from pathlib import Path

import pytest
import tomllib

ROOT = Path(__file__).resolve().parent.parent
LAYER_RULES = ROOT / ".claude" / "hooks" / "layer_rules.py"

# The imports routes had when route-infra came in. Shrink this set as they move behind services
# (#118).
FROZEN_EXEMPTIONS = {
    "app.api.routes -> app.infra.persistence.db",
    "app.api.routes -> app.infra.persistence.repo_prompt",
    "app.api.routes -> app.infra.persistence.unit_of_work",
    "app.api.routes -> app.infra.slot_resolver_files",
    "app.api.routes -> app.learning.infra.summary_snapshot",
    "app.api.onboarding_routes -> app.infra.slot_resolver_files",
}

PLANTED = "from app.infra.persistence.repo_prompt import SQLAlchemyPromptRepo\n"


def _contracts(root: Path = ROOT) -> list[dict]:
    config = tomllib.loads((root / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["importlinter"]["contracts"]


def _route_contract(root: Path = ROOT) -> dict:
    return next(c for c in _contracts(root) if c["id"] == "route-infra")


@pytest.fixture
def layer_rules():
    """The hooks' own module, loaded by path (mutmut's copy of the repo has no .claude/hooks/)."""
    if not LAYER_RULES.is_file():
        pytest.skip(".claude/hooks not in this checkout")
    spec = importlib.util.spec_from_file_location("layer_rules", LAYER_RULES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_route_exemptions_never_grow():
    added = set(_route_contract()["ignore_imports"]) - FROZEN_EXEMPTIONS
    assert not added, (
        f"New route-infra exemptions: {sorted(added)}. Move the import behind an application "
        "service and wire the adapter in app/api/dependencies.py instead. Adding a line to "
        "FROZEN_EXEMPTIONS is a Tier 1 test edit (CLAUDE.md, 'Who reviews what')."
    )


def _imported_modules(module: str) -> set[str]:
    path = ROOT / Path(*module.split(".")).with_suffix(".py")
    found = set()
    for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
        if isinstance(node, ast.Import):
            found |= {alias.name for alias in node.names}
        elif isinstance(node, ast.ImportFrom) and node.module and not node.level:
            found.add(node.module)
    return found


def test_every_exemption_is_still_an_import():
    """import-linter only warns on an unmatched line (pyproject.toml), so a stale one fails here."""
    stale = [
        entry
        for entry in _route_contract()["ignore_imports"]
        if entry.split(" -> ")[1] not in _imported_modules(entry.split(" -> ")[0])
    ]
    assert not stale, (
        f"These route-infra exemptions match no import any more: {stale}. Remove them from "
        "ignore_imports in pyproject.toml and from FROZEN_EXEMPTIONS here."
    )


def test_the_shared_transaction_exemption_is_still_used():
    """Each layer's repository imports the shared plumbing its ignore line allows (ADR 0011)."""
    target = "app.infra.persistence.transaction"
    users = {
        "identity-lower-infra": "app.identity.infra.repo_user",
        "learning-lower-infra": "app.learning.infra.repo_learner",
    }
    contracts = {c["id"]: c for c in _contracts()}
    for contract_id, repo in users.items():
        assert contracts[contract_id]["ignore_imports"] == [
            f"{repo.rsplit('.', 1)[0]}.* -> {target}"
        ]
        assert target in _imported_modules(repo), f"{repo} no longer imports {target}"


def test_every_route_module_is_under_the_contract():
    routes = {
        f"app.api.{p.stem}" for p in (ROOT / "app" / "api").glob("*.py") if "routes" in p.stem
    }
    assert routes == set(_route_contract()["source_modules"]), (
        "Every app/api/*routes*.py belongs in route-infra's source_modules in pyproject.toml."
    )


def test_edit_guard_honours_route_exemptions(layer_rules):
    contracts = _contracts()
    routes = (ROOT / "app" / "api" / "routes.py").read_text(encoding="utf-8")
    onboarding = (ROOT / "app" / "api" / "onboarding_routes.py").read_text(encoding="utf-8")

    def route_hits(rel: str, text: str) -> list:
        return [
            hit for hit in layer_rules.bad_imports(rel, text, contracts) if hit[2] == "route-infra"
        ]

    assert route_hits("app/api/routes.py", routes) == []
    assert route_hits("app/api/onboarding_routes.py", onboarding) == []
    hits = route_hits("app/api/onboarding_routes.py", onboarding + PLANTED)
    assert [module for _, module, _ in hits] == [
        "app.infra.persistence.repo_prompt.SQLAlchemyPromptRepo"
    ]


def test_edit_guard_honours_a_wildcard_exemption(layer_rules):
    contract = {
        "id": "c",
        "type": "forbidden",
        "source_modules": ["app.x"],
        "forbidden_modules": ["app.infra"],
        "ignore_imports": ["app.x.infra.* -> app.infra.persistence.**"],
    }
    source = "from app.infra.persistence.deep.mod import y\n"
    assert layer_rules.bad_imports("app/x/infra/repo.py", source, [contract]) == []
    assert layer_rules.bad_imports("app/x/application/svc.py", source, [contract]) == [
        (1, "app.infra.persistence.deep.mod.y", "c")
    ]
