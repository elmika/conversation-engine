"""The frontend lint exemptions only ever shrink (BR-3, the route-infra pattern of #118).

ESLint (`frontend/eslint.config.mjs`) has two kinds of exemption, both frozen at what the real
tree needed when the rules came in:

- `complexity`, `max-depth`, `max-lines-per-function`: one
  `// eslint-disable-next-line <rule> -- #<issue>` above each offending function. ESLint fails a
  directive that no longer suppresses anything (`reportUnusedDisableDirectives`); these tests fail
  a new one, a file-wide disable, and an inline config comment that changes the limit.
- `api-import`: the components and pages in `frontend/lint-exemptions.json`, which import the API
  client or call `fetch`. These tests fail a new entry and a stale one.

The limits themselves (complexity 10, max-depth 4, max-lines-per-function 150 in the ESLint
config, `frontend-max-lines` 300 in pyproject.toml) stay where they were set, the frontend
file-length ceilings (`[tool.lint-limits.ceilings]`) never grow, and the edit guard
(`.claude/hooks/frontend_rules.py`) reads the exemptions the way ESLint does.

Adding to any FROZEN_ value here is a Tier 1 test edit (CLAUDE.md, "Who reviews what").
"""

import importlib.util
import json
import re
import shutil
import sys
from pathlib import Path

import pytest
import tomllib

ROOT = Path(__file__).resolve().parent.parent
FRONTEND = ROOT / "frontend"
EXEMPTIONS = FRONTEND / "lint-exemptions.json"
FRONTEND_RULES = ROOT / ".claude" / "hooks" / "frontend_rules.py"
sys.path.insert(0, str(ROOT / "scripts"))

from lint import file_length_problems  # noqa: E402
from tracked_files import tracked_files  # noqa: E402

ISSUE = 129  # BR-3
RULES = ("complexity", "max-depth", "max-lines-per-function")
TIER_1 = "Adding to it is a Tier 1 test edit (CLAUDE.md, 'Who reviews what')."

# The components and pages that call the API directly (relative to frontend/, as in the json).
FROZEN_API_IMPORT = {
    "app/page.tsx",
    "components/UserIdGate.tsx",
    "components/admin/AdminConversationsTable.tsx",
    "components/admin/AdminTokenGate.tsx",
    "components/admin/DeletePromptDialog.tsx",
    "components/admin/PromptDialog.tsx",
    "components/chat/ChatShell.tsx",
}

# (rule, file): how many `eslint-disable-next-line` directives name that rule in that file.
FROZEN_DISABLES = {
    ("complexity", "frontend/components/UserIdGate.tsx"): 1,
    ("complexity", "frontend/components/admin/PromptCard.tsx"): 1,
    ("max-lines-per-function", "frontend/components/admin/PromptCard.tsx"): 1,
    ("complexity", "frontend/components/admin/PromptDialog.tsx"): 1,
    ("complexity", "frontend/components/chat/ChatShell.tsx"): 2,
    ("max-lines-per-function", "frontend/components/chat/ChatShell.tsx"): 1,
    ("complexity", "frontend/components/history/ConversationListItem.tsx"): 1,
    ("complexity", "frontend/hooks/useStreamingChat.ts"): 3,
    ("max-depth", "frontend/hooks/useStreamingChat.ts"): 2,
    ("max-lines-per-function", "frontend/hooks/useStreamingChat.ts"): 1,
    ("complexity", "frontend/lib/export-conversation.ts"): 1,
}

# The frontend files over frontend-max-lines when the limit came in, at their length then.
FROZEN_CEILINGS = {
    "frontend/components/chat/ChatShell.tsx": 492,
    "frontend/hooks/useStreamingChat.ts": 365,
    "frontend/lib/api-client.ts": 398,
    "frontend/tests/components/ChatShell.test.tsx": 313,
}

# The limits themselves: raising one would let everything through without a new exemption.
ESLINT_CONFIG = FRONTEND / "eslint.config.mjs"
FROZEN_LIMITS = {"complexity": 10, "max-depth": 4, "max-lines-per-function": 150}
FROZEN_FRONTEND_MAX_LINES = 300
# `<rule>: ["error", <n>` or, for max-lines-per-function, `<rule>: ["error", { …max: <n>`.
_LIMIT = r"""["']?{rule}["']?\s*:\s*\[\s*["']error["']\s*,\s*(?:\{{[^}}]*\bmax\s*:\s*)?(\d+)"""
# Any use of the rule as a config key, so a second block can't switch it off or reset it.
_RULE_KEY = r"""["']?(?<![\w-]){rule}["']?\s*:"""

# Any `eslint-disable…` comment and what follows it on the line.
DIRECTIVE = re.compile(r"eslint-disable(?P<kind>-next-line|-line)?\b(?P<rest>[^\n]*)")
# The one allowed form: `eslint-disable-next-line <rules> -- #<issue>`.
ALLOWED = re.compile(r"^\s+(?P<rules>[\w/@-]+(?:\s*,\s*[\w/@-]+)*)\s+--\s+#\d+\b")
# An inline config comment: `/* eslint complexity: ["error", 99] */`.
INLINE_CONFIG = re.compile(r"/\*\s*eslint\s+(?P<body>[^*]*)")
API_USE = re.compile(r"""["']@/lib/api-client["']|(?<![\w.$])fetch\s*\(""")


def _tracked_frontend() -> list[str]:
    """Tracked frontend .ts/.tsx files, repo-relative."""
    if not EXEMPTIONS.is_file():
        pytest.skip("frontend/ not in this checkout")
    if shutil.which("git") is None:
        pytest.skip("needs git")
    tracked, error = None, "git ls-files failed"
    try:
        tracked = tracked_files([], ROOT)
    except SystemExit as e:  # an empty list: say so, not "every exemption is stale"
        error = str(e.code)
    if tracked is None:
        pytest.fail(error, pytrace=False)
    files = [f for f in tracked if f.startswith("frontend/") and f.endswith((".ts", ".tsx"))]
    assert files, "git ls-files listed no frontend .ts/.tsx files"
    return files


def _api_import() -> list[str]:
    return json.loads(EXEMPTIONS.read_text(encoding="utf-8"))["api-import"]


def _rules_named(rest: str) -> list[str]:
    """The rules a directive names; an empty list means every rule."""
    names = rest.split("--")[0].split("*/")[0]
    return [r.strip() for r in names.split(",") if r.strip()]


def directive_problems(rel: str, text: str) -> tuple[dict, list[str]]:
    """({(rule, rel): count} of allowed directives, [problems]) for one file's text."""
    counts: dict = {}
    problems = []
    for n, line in enumerate(text.splitlines(), start=1):
        for m in DIRECTIVE.finditer(line):
            named = _rules_named(m["rest"])
            ours = [r for r in named if r in RULES] if named else list(RULES)
            if not ours:
                continue
            allowed = ALLOWED.match(m["rest"])
            if m["kind"] != "-next-line" or not allowed:
                problems.append(
                    f"{rel}:{n}: `{m.group(0).strip()}` exempts {', '.join(ours)} outside the "
                    "one allowed form, `// eslint-disable-next-line <rule> -- #<issue>` above "
                    "the function."
                )
                continue
            for rule in ours:
                counts[(rule, rel)] = counts.get((rule, rel), 0) + 1
        for m in INLINE_CONFIG.finditer(line):
            changed = [r for r in RULES if re.search(rf"\b{re.escape(r)}\s*:", m["body"])]
            if changed:
                problems.append(
                    f"{rel}:{n}: an inline `/* eslint … */` config changes {', '.join(changed)}; "
                    "the limits live in frontend/eslint.config.mjs only."
                )
    return counts, problems


def _all_directives() -> tuple[dict, list[str]]:
    counts: dict = {}
    problems: list[str] = []
    for rel in _tracked_frontend():
        c, p = directive_problems(rel, (ROOT / rel).read_text(encoding="utf-8"))
        counts |= c
        problems += p
    return counts, problems


# ── function exemptions (inline directives) ──────────────────────────────────


def test_function_exemptions_never_grow():
    counts, _ = _all_directives()
    grown = {key: n for key, n in counts.items() if n > FROZEN_DISABLES.get(key, 0)}
    assert not grown, (
        f"New eslint-disable directives for a size or complexity rule: {grown}. Split the "
        "function instead: extract the branches into helpers or a hook. FROZEN_DISABLES may "
        f"only go down. {TIER_1}"
    )


def test_function_exemptions_only_take_the_allowed_form():
    _, problems = _all_directives()
    assert not problems, "\n".join(problems)


def test_frozen_function_exemptions_shrink_with_the_code():
    counts, _ = _all_directives()
    shrunk = {key: n for key, n in FROZEN_DISABLES.items() if counts.get(key, 0) < n}
    assert not shrunk, (
        f"Fewer directives than frozen: {shrunk} (now {[counts.get(k, 0) for k in shrunk]}). "
        "Lower or remove those entries in FROZEN_DISABLES, so they can't grow back."
    )


def test_every_directive_names_the_issue():
    for rel in _tracked_frontend():
        text = (ROOT / rel).read_text(encoding="utf-8")
        for m in DIRECTIVE.finditer(text):
            if any(r in RULES for r in _rules_named(m["rest"])):
                assert f"-- #{ISSUE}" in m["rest"], f"{rel}: {m.group(0)} should cite #{ISSUE}"


@pytest.mark.parametrize(
    "line",
    [
        "/* eslint-disable complexity */",
        "// eslint-disable-line complexity -- #1",
        "// eslint-disable-next-line complexity",
        "// eslint-disable-next-line",
        '/* eslint complexity: ["error", 99] */',
        "/* eslint-disable */",
    ],
)
def test_directive_check_catches_a_way_round(line):
    _, problems = directive_problems("frontend/x.ts", line + "\n")
    assert len(problems) == 1


def test_directive_check_counts_the_allowed_form():
    text = (
        "// eslint-disable-next-line complexity, max-lines-per-function -- #1\n"
        "{/* eslint-disable-next-line max-depth -- #1 */}\n"
        "// eslint-disable-line react-hooks/exhaustive-deps\n"
    )
    counts, problems = directive_problems("frontend/x.tsx", text)
    assert problems == []
    assert counts == {
        ("complexity", "frontend/x.tsx"): 1,
        ("max-lines-per-function", "frontend/x.tsx"): 1,
        ("max-depth", "frontend/x.tsx"): 1,
    }


# ── api-import (per-file list) ───────────────────────────────────────────────


def test_api_import_exemptions_never_grow():
    _tracked_frontend()
    added = set(_api_import()) - FROZEN_API_IMPORT
    assert not added, (
        f"New api-import exemptions: {sorted(added)}. Move the call into a hook in hooks/ "
        f"(TanStack Query) that goes through the BFF. FROZEN_API_IMPORT may only go down. {TIER_1}"
    )


def test_every_api_import_exemption_still_calls_the_api():
    _tracked_frontend()
    stale = [
        f for f in _api_import() if not API_USE.search((FRONTEND / f).read_text(encoding="utf-8"))
    ]
    assert not stale, (
        f"These api-import exemptions no longer import @/lib/api-client or call fetch: {stale}. "
        "Remove them from frontend/lint-exemptions.json and from FROZEN_API_IMPORT here."
    )


# ── file length ──────────────────────────────────────────────────────────────


def _ceilings() -> dict:
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return config["tool"]["lint-limits"]["ceilings"]


def test_frontend_ceilings_never_grow():
    frontend = {k: v for k, v in _ceilings().items() if k.startswith("frontend/")}
    grown = {k: v["lines"] for k, v in frontend.items() if v["lines"] > FROZEN_CEILINGS.get(k, 0)}
    assert not grown, (
        f"Frontend ceilings over their frozen length: {grown}. Split the file instead. "
        f"FROZEN_CEILINGS may only go down. {TIER_1}"
    )
    assert all(v["issue"] == ISSUE for v in frontend.values())


def test_frontend_files_have_their_own_limit(tmp_path):
    limits = {"max-lines": 5, "frontend-max-lines": 3, "ceilings": {}}
    for rel in ("frontend/a.tsx", "frontend/b.ts", "frontend/ok.ts", "other/c.ts"):
        (tmp_path / rel).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / rel).write_text("x\n" * (3 if "ok" in rel else 4))
    problems = file_length_problems(
        ["frontend/a.tsx", "frontend/b.ts", "frontend/ok.ts", "other/c.ts"], limits, root=tmp_path
    )
    assert [p.split(":")[0] for p in problems] == ["frontend/a.tsx", "frontend/b.ts"]
    assert "over the 3-line limit" in problems[0]
    assert "component, hook or group of helpers" in problems[0]


# ── the limits themselves ────────────────────────────────────────────────────


def eslint_limits(config: str) -> tuple[dict, list[str]]:
    """({rule: limit} as set once in the config, [problems]) for eslint.config.mjs's text."""
    code = re.sub(r"/\*.*?\*/", "", config, flags=re.S)
    code = "\n".join(line for line in code.splitlines() if not line.lstrip().startswith("//"))
    limits, problems = {}, []
    for rule in FROZEN_LIMITS:
        keys = len(re.findall(_RULE_KEY.format(rule=re.escape(rule)), code))
        values = re.findall(_LIMIT.format(rule=re.escape(rule)), code)
        if keys != 1 or len(values) != 1:
            problems.append(
                f"{rule} is set {keys} times, {len(values)} of them as an error with a limit: "
                "set it once, as an error, in the one block that covers every .ts/.tsx file."
            )
            continue
        limits[rule] = int(values[0])
    return limits, problems


def test_eslint_limits_stay_where_they_were_set():
    if not ESLINT_CONFIG.is_file():
        pytest.skip("frontend/ not in this checkout")
    limits, problems = eslint_limits(ESLINT_CONFIG.read_text(encoding="utf-8"))
    assert not problems, "\n".join(problems)
    assert limits == FROZEN_LIMITS, (
        f"frontend/eslint.config.mjs has limits {limits}, frozen at {FROZEN_LIMITS}. Don't raise "
        f"a limit to make code pass: split the function. {TIER_1}"
    )


def test_frontend_max_lines_stays_where_it_was_set():
    config = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    limit = config["tool"]["lint-limits"]["frontend-max-lines"]
    assert limit == FROZEN_FRONTEND_MAX_LINES, (
        f"frontend-max-lines is {limit}, frozen at {FROZEN_FRONTEND_MAX_LINES}. Split the file "
        f"instead. {TIER_1}"
    )


_DEPTH_AND_LENGTH = '"max-depth": ["error", 4], "max-lines-per-function": ["error", { max: 150 }],'


@pytest.mark.parametrize(
    "complexity",
    [
        "",  # removed
        'complexity: ["error", 10], complexity: "off",',  # switched off in a later block
        '"complexity": ["warn", 10],',  # a warning doesn't fail `make lint`
        'complexity: ["error", 10], "complexity": ["error", 99],',  # reset in a later block
    ],
)
def test_limit_check_catches_a_way_round(complexity):
    _, problems = eslint_limits(complexity + _DEPTH_AND_LENGTH)
    assert [p.split()[0] for p in problems] == ["complexity"]


def test_limit_check_reads_the_config_shape():
    config = (
        '// complexity: ["error", 99] in a comment is ignored\n'
        'complexity: ["error", 10],\n"max-depth": ["error", 4],\n'
        '"max-lines-per-function": [\n  "error",\n  { max: 150, skipBlankLines: true },\n],\n'
    )
    assert eslint_limits(config) == (FROZEN_LIMITS, [])


# ── the edit guard reads the exemptions the way ESLint does ──────────────────


@pytest.fixture
def frontend_rules():
    """The hooks' own module, loaded by path (mutmut's copy of the repo has no .claude/hooks/)."""
    if not FRONTEND_RULES.is_file():
        pytest.skip(".claude/hooks not in this checkout")
    spec = importlib.util.spec_from_file_location("frontend_rules", FRONTEND_RULES)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


PLANTED_IMPORT = 'import { endSession } from "@/lib/api-client";\n'
CLEAN_COMPONENT = "frontend/components/history/ConversationListItem.tsx"


def test_edit_guard_is_quiet_on_the_real_tree(frontend_rules):
    hits = {
        rel: reason
        for rel in _tracked_frontend()
        if (reason := frontend_rules.check(ROOT, rel, (ROOT / rel).read_text(encoding="utf-8")))
    }
    assert hits == {}


def test_edit_guard_blocks_a_planted_import(frontend_rules):
    exempt = frontend_rules.load_api_exemptions(ROOT)
    text = (ROOT / CLEAN_COMPONENT).read_text(encoding="utf-8")
    assert frontend_rules.api_hits(CLEAN_COMPONENT, PLANTED_IMPORT + text, exempt) == [
        (1, "import @/lib/api-client")
    ]
    assert frontend_rules.api_hits(CLEAN_COMPONENT, text + "fetch('/x')\n", exempt) == [
        (len(text.splitlines()) + 1, "fetch(")
    ]


def test_edit_guard_exempts_what_eslint_exempts(frontend_rules):
    exempt = frontend_rules.load_api_exemptions(ROOT)
    assert exempt == {f"frontend/{f}" for f in _api_import()}
    for rel in exempt:
        assert frontend_rules.api_hits(rel, PLANTED_IMPORT, exempt) == []
    # BFF routes, hooks and lib may call the API.
    for rel in ("frontend/app/api/x/route.ts", "frontend/hooks/useX.ts", "frontend/lib/x.ts"):
        assert frontend_rules.api_hits(rel, PLANTED_IMPORT + "fetch('/x')\n", exempt) == []


@pytest.mark.parametrize(
    "specifier, forbidden",
    [
        ("@/lib/api-client", True),
        ("../../lib/api-client", True),
        ("@/app/api/conversations/route", True),
        ("../api/x", False),
        ("@/lib/utils", False),
        ("@/hooks/useStreamingChat", False),
    ],
)
def test_edit_guard_import_patterns(frontend_rules, specifier, forbidden):
    text = f'import {{ x }} from "{specifier}";\n'
    hits = frontend_rules.api_hits(CLEAN_COMPONENT, text, set())
    assert bool(hits) is forbidden


@pytest.mark.parametrize(
    "line, what",
    [
        ('window.fetch("/x");', "window.fetch"),
        ("const f = globalThis.fetch;", "globalThis.fetch"),
    ],
)
def test_edit_guard_blocks_fetch_through_the_global_object(frontend_rules, line, what):
    assert frontend_rules.api_hits(CLEAN_COMPONENT, line + "\n", set()) == [(1, what)]


def test_edit_guard_ignores_method_calls_named_fetch(frontend_rules):
    text = "query.refetch();\nprefetch(x);\nclient.fetch(y);\n"
    assert frontend_rules.api_hits(CLEAN_COMPONENT, text, set()) == []


def test_edit_guard_length(frontend_rules):
    limit, ceilings = frontend_rules.load_length_limits(ROOT)
    assert limit == 300
    assert frontend_rules.length_problem(CLEAN_COMPONENT, "x\n" * 300, limit, ceilings) is None
    assert "over the 300-line" in frontend_rules.length_problem(
        CLEAN_COMPONENT, "x\n" * 301, limit, ceilings
    )
    capped = "frontend/lib/api-client.ts"
    cap = ceilings[capped]["lines"]
    assert frontend_rules.length_problem(capped, "x\n" * cap, limit, ceilings) is None
    assert "over its ceiling" in frontend_rules.length_problem(
        capped, "x\n" * (cap + 1), limit, ceilings
    )
