"""Mutation score for `make mutation`: killed / (total − equivalent survivors), by rule.

Runs in the test image, from the repo root, after `mutmut run` (see `make mutation`).

Each layer ([tool.mutmut] source_paths in pyproject.toml) has its own score against the same bar,
so a weak layer can't hide behind a strong one. A layer with no mutants is an error, not a pass.

Decision (Mika), B4 (#75): bar 85%. Score = killed / (total − equivalents). "No tests"
mutants count as survived, and their count is reported separately (untested code). A log
mutant is equivalent only when its log is not the behaviour (a pinned log, or a security,
key or spend warning, stays in the denominator). Defaults that every caller overrides are
dead code, not equivalent.

Equivalence is decided by RULES below, never by mutant id: mutmut ids carry the module path
and a per-function index, so any edit renumbers them. Each rule matches the *shape* of the
change, and the rules for one-off equivalences also name the function (no module path), so
they survive the code moving to another module. A survivor no rule covers is listed with its
diff: triage it, then add a test or a rule.

scripts/mutation_equivalents_snapshot.tsv holds the 115 ids the rules covered when they
were written (2026-12-16, B4). The report says whether today's run still matches it. After
code moves or edits, ids differ: read the difference, then refresh the snapshot.

Reads mutmut 3.10.0 internals (pinned in the dev group) to diff all survivors in one
process; `mutmut show` per survivor costs over a second each.
"""

from __future__ import annotations

import ast
import difflib
import re
import sys
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

BAR = 0.85
BELOW_BAR = 3  # exit code. A crash exits 1, so scripts/mutation.sh can tell the two apart.
SNAPSHOT = Path(__file__).with_name("mutation_equivalents_snapshot.tsv")

# A log whose presence or text is the behaviour. Its mutants stay in the denominator.
PINNED_LOG = re.compile(
    r"progress-wrap-up prompt not found"  # the only trace of the 2026-09-18 production bug
    r"|api.?key|secret|credential|password|spend|cost|budget",
    re.IGNORECASE,
)


@dataclass
class Mutant:
    id: str
    function: str  # bare name: no module path, class or mutant index
    pairs: list[tuple[str, str]]  # (removed, added) lines changed one for one, stripped
    removed: list[str]  # every removed line, stripped
    added: list[str]  # every added line, stripped
    changed: set[int]  # 0-based lines of the original function the mutant touches
    source: str  # the original function
    log_calls: list[tuple[set[int], str]] = field(default_factory=list)  # (lines, text)

    def only_logs(self) -> bool:
        lines = set().union(*(span for span, _ in self.log_calls)) if self.log_calls else set()
        return bool(self.changed) and self.changed <= lines

    def touched_log_text(self) -> str:
        return "\n".join(text for span, text in self.log_calls if span & self.changed)

    def only_kwarg(self, kwarg: str, allowed: Callable[[str | None], bool]) -> bool:
        """Every changed line differs only in `kwarg`, and its new value passes `allowed`."""
        if not self.pairs or len(self.pairs) != len(self.removed):
            return False
        for removed, added in self.pairs:
            if _drop_kwarg(removed, kwarg) != _drop_kwarg(added, kwarg) or removed == added:
                return False
            value = re.search(rf"\b{kwarg}=([^,)]+)", added)
            if not allowed(value.group(1).strip() if value else None):
                return False
        return True

    def each_pair(self, test: Callable[[str, str], bool]) -> bool:
        return (
            bool(self.pairs)
            and len(self.pairs) == len(self.removed)
            and all(test(removed, added) for removed, added in self.pairs)
        )


def _drop_kwarg(line: str, kwarg: str) -> str:
    line = re.sub(rf"\b{kwarg}=[^,)]+", "", line)
    line = re.sub(r",\s*(?=[,)])", "", line)  # the comma the kwarg leaves behind
    return re.sub(r"\(\s*,\s*", "(", line).replace(" ", "")


def _utf8_or_locale(value: str | None) -> bool:
    # The locale is C.UTF-8 in the test and prod images, so the default codec is utf-8 too.
    return value in (None, "None") or value.strip("\"'").lower() == "utf-8"


def _only_logged(m: Mutant) -> bool:
    """`name = …` → `name = None`, where `name` is read only inside log calls."""
    if len(m.pairs) != 1 or len(m.removed) != 1:
        return False
    removed, added = m.pairs[0]
    target = re.fullmatch(r"(\w+) = .+", removed)
    if not target or added != f"{target.group(1)} = None":
        return False
    reads = [
        node.lineno - 1
        for node in ast.walk(ast.parse(m.source))
        if isinstance(node, ast.Name) and node.id == target.group(1)
        if isinstance(node.ctx, ast.Load)
    ]
    logged = set().union(*(span for span, _ in m.log_calls)) if m.log_calls else set()
    return bool(reads) and set(reads) <= logged


def _wrapped_in_xx(removed: str, added: str) -> bool:
    message = re.fullmatch(r'raise ValueError\("(.*)"\)', removed)
    return message is not None and added == f'raise ValueError("XX{message.group(1)}XX")'


@dataclass
class Rule:
    name: str
    equivalent: bool
    reason: str
    matches: Callable[[Mutant], bool]


RULES = [
    # Not equivalent: matched so they are known, and kept in the denominator.
    Rule(
        "dead-default",
        False,
        'a `user_id="default"` default every caller overrides: dead code',
        lambda m: any(re.search(r'user_id: str = "default"', line) for line in m.removed),
    ),
    Rule(
        "pinned-log",
        False,
        "a log whose presence or text is the behaviour (PINNED_LOG)",
        lambda m: m.only_logs() and bool(PINNED_LOG.search(m.touched_log_text())),
    ),
    # Equivalent anywhere.
    Rule(
        "log",
        True,
        "changes only the text or arguments of a log call",
        Mutant.only_logs,
    ),
    Rule(
        "log-only-value",
        True,
        "sets to None a value that is only ever read by log calls",
        _only_logged,
    ),
    Rule(
        "encoding",
        True,
        '"utf-8", "UTF-8" and the locale default (C.UTF-8 in the images) are the same codec',
        lambda m: m.only_kwarg("encoding", _utf8_or_locale),
    ),
    # Equivalent in one function: the reason depends on that function's callers.
    Rule(
        "ensure-ascii",
        True,
        "load_summary_snapshot is the only reader; json.loads undoes \\u escapes",
        lambda m: (
            m.function == "save_summary_snapshot"
            and m.only_kwarg("ensure_ascii", lambda value: True)
        ),
    ),
    Rule(
        "mkdir-parents",
        True,
        "the user dir's mkdir(parents=True) runs first and creates the shared sections dir",
        lambda m: (
            m.function == "complete_setup"
            and m.only_kwarg("parents", lambda value: value in (None, "None", "False"))
        ),
    ),
    Rule(
        "no-learner-message",
        True,
        "differs only when there is no learner message; every caller then skips",
        lambda m: (
            m.function == "_last_exchange"
            and (
                (m.removed == ["None,", ")"] and m.added == [")"])
                or m.each_pair(lambda r, a: r.replace(", -1, -1)", ", -2, -1)") == a != r)
                or m.each_pair(lambda r, a: r == 'return "", ""' and a.startswith("return "))
            )
        ),
    ),
    Rule(
        "blank-token",
        True,
        'int("") and int("XXXX") both raise, so both give None',
        lambda m: (
            m.function == "parse_extracted_minutes"
            and m.each_pair(lambda r, a: r.replace('else ""', 'else "XXXX"') == a != r)
        ),
    ),
    Rule(
        "snapshot-error-text",
        True,
        "the route replaces this ValueError with its own 404 detail",
        lambda m: (
            m.function == "_snapshot_path"
            and m.each_pair(lambda r, a: all(s.startswith("raise ValueError(") for s in (r, a)))
        ),
    ),
    Rule(
        "keep-going-error-text",
        True,
        "the only caller catches and logs it; tests match a substring XX…XX keeps",
        lambda m: m.function == "keep_going" and m.each_pair(_wrapped_in_xx),
    ),
    Rule(
        "regex-case",
        True,
        "the pattern is compiled with re.IGNORECASE: a case change matches the same text",
        lambda m: (
            m.function == "build_session_summary"
            and "re.IGNORECASE" in m.source
            and m.each_pair(lambda r, a: r != a and r.lower() == a.lower())
        ),
    ),
    Rule(
        "elapsed-without-start",
        True,
        "with no start, elapsed time only feeds max(length, elapsed), and length is ≥ 1",
        lambda m: (
            m.function == "_elapsed_minutes"
            and m.each_pair(lambda r, a: (r, a) == ("return 0.0", "return 1.0"))
        ),
    ),
]


def classify(m: Mutant) -> Rule | None:
    return next((rule for rule in RULES if rule.matches(m)), None)


def _log_calls(source: str) -> list[tuple[set[int], str]]:
    lines = source.split("\n")
    calls = []
    for node in ast.walk(ast.parse(source)):
        if not (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)):
            continue
        owner = node.func.value
        name = owner.id if isinstance(owner, ast.Name) else getattr(owner, "attr", "")
        if name == "logger":
            span = set(range(node.lineno - 1, node.end_lineno or node.lineno))
            calls.append((span, "\n".join(lines[i] for i in sorted(span))))
    return calls


def build_mutant(mutant_id: str, original: str, mutated: str) -> Mutant:
    before, after = original.split("\n"), mutated.split("\n")
    pairs: list[tuple[str, str]] = []
    removed: list[str] = []
    added: list[str] = []
    changed: set[int] = set()
    matcher = difflib.SequenceMatcher(a=before, b=after, autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        old = [line.strip() for line in before[i1:i2]]
        new = [line.strip() for line in after[j1:j2]]
        removed += old
        added += new
        if len(old) == len(new):
            pairs += zip(old, new)
        changed |= set(range(i1, i2)) if i2 > i1 else {max(i1 - 1, 0)}
    function = re.sub(r"__mutmut_\d+$", "", mutant_id.rsplit(".", 1)[-1])
    function = function.split("ǁ")[-1].removeprefix("x_")
    log_calls = _log_calls(original)
    return Mutant(mutant_id, function, pairs, removed, added, changed, original, log_calls)


def _mutmut_results() -> tuple[dict[str, str], dict[str, Mutant]]:
    """Status of every mutant, and a Mutant for every survivor (mutmut 3.10.0 internals)."""
    import libcst as cst
    from mutmut.mutation.data import SourceFileMutationData
    from mutmut.mutation.diff_apply import (
        read_functions_from_index,
        read_mutant_function,
        read_mutants_module,
        read_original_function,
    )
    from mutmut.stats import status_by_exit_code
    from mutmut.utils.file_utils import walk_mutatable_files

    status, survivors = {}, {}
    for path in walk_mutatable_files():
        data = SourceFileMutationData(path=path)
        data.load()
        for mutant_id, exit_code in data.exit_code_by_key.items():
            status[mutant_id] = status_by_exit_code[exit_code]
            if status[mutant_id] != "survived":
                continue
            functions = read_functions_from_index(mutant_id, path)
            if functions is None:
                module = read_mutants_module(path)
                functions = (
                    read_original_function(module, mutant_id),
                    read_mutant_function(module, mutant_id),
                )
            original, mutated = (cst.Module([f]).code.strip() for f in functions)
            survivors[mutant_id] = build_mutant(mutant_id, original, mutated)
    return status, survivors


def _read_snapshot() -> dict[str, str]:
    lines = SNAPSHOT.read_text(encoding="utf-8").splitlines()
    rows = (line.split("\t") for line in lines if line and not line.startswith("#"))
    return {mutant_id: rule for rule, mutant_id in rows}


@dataclass(frozen=True)
class LayerScore:
    layer: str  # an entry of source_paths, like "app/learning/"
    killed: int
    total: int
    equivalent: int

    @property
    def score(self) -> float:
        return self.killed / (self.total - self.equivalent)

    @property
    def passes(self) -> bool:
        return self.score >= BAR

    def __str__(self) -> str:
        return (
            f"{self.layer}: {self.killed} / ({self.total} − {self.equivalent} equivalent) = "
            f"{self.score:.1%} · bar {BAR:.0%}: {'PASS' if self.passes else 'FAIL'}"
        )


def layer_scores(
    status: dict[str, str], equivalent: set[str], layers: list[str]
) -> list[LayerScore]:
    """One score per layer. Raises ValueError for a layer that has nothing to score."""
    scores = []
    for layer in layers:
        package = layer.strip("/").removesuffix(".py").replace("/", ".") + "."  # a dir or a file
        ids = {i for i in status if i.startswith(package)}
        if ids <= equivalent:
            raise ValueError(f"{layer} has no mutants to score: check source_paths and the run")
        killed = sum(1 for i in ids if status[i] == "killed")
        scores.append(LayerScore(layer, killed, len(ids), len(ids & equivalent)))
    return scores


def unscored_functions(source: str) -> list[str]:
    """Functions mutmut leaves alone because they're decorated (it does mutate a lone
    staticmethod or classmethod). A layer's score says nothing about them."""
    return [
        node.name
        for node in ast.walk(ast.parse(source))
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef))
        if node.decorator_list
        if [ast.unparse(d) for d in node.decorator_list] not in (["staticmethod"], ["classmethod"])
    ]


def _print_unscored(layer: str) -> None:
    paths = [Path(layer)] if layer.endswith(".py") else sorted(Path(layer).rglob("*.py"))
    for path in paths:
        names = unscored_functions(path.read_text(encoding="utf-8"))
        if names:
            print(f"    not scored (decorated, mutmut skips them): {path}: {', '.join(names)}")


def _layers() -> list[str]:
    import tomllib  # Python 3.11+, like the image

    with Path("pyproject.toml").open("rb") as f:
        return tomllib.load(f)["tool"]["mutmut"]["source_paths"]


def main() -> int:  # noqa: C901  # #95
    status, survivors = _mutmut_results()
    if not status:
        print("No mutmut results: run `mutmut run` first.")
        return 1
    count = {s: sum(1 for v in status.values() if v == s) for s in set(status.values())}
    total, killed = len(status), count.get("killed", 0)

    by_rule: dict[str, list[str]] = {rule.name: [] for rule in RULES}
    uncovered = []
    for mutant_id, mutant in sorted(survivors.items()):
        rule = classify(mutant)
        if rule:
            by_rule[rule.name].append(mutant_id)
        else:
            uncovered.append(mutant)
    equivalent = {i for rule in RULES if rule.equivalent for i in by_rule[rule.name]}
    scores = layer_scores(status, equivalent, _layers())

    print(", ".join(f"{s} {n}" for s, n in sorted(count.items())) + f" · total {total}")
    print(f"raw = {killed} / {total} = {killed / total:.1%}")
    print(f"no tests (untested code, counted as survived): {count.get('no tests', 0)}")
    for mutant_id in sorted(i for i, s in status.items() if s == "no tests"):
        print(f"  {mutant_id}")
    print()
    for rule in RULES:
        label = "equivalent" if rule.equivalent else "not equivalent"
        print(f"{rule.name} ({label}): {len(by_rule[rule.name])}: {rule.reason}")
        if not rule.equivalent:
            for mutant_id in by_rule[rule.name]:
                print(f"  {mutant_id}")
    print(f"\nsurvivors no rule covers: {len(uncovered)}")
    for mutant in uncovered:
        print(f"  {mutant.id}")
        print("\n".join(f"    - {line}" for line in mutant.removed))
        print("\n".join(f"    + {line}" for line in mutant.added))

    snapshot = _read_snapshot()
    now = {i: rule.name for rule in RULES if rule.equivalent for i in by_rule[rule.name]}
    same = {i for i in now if snapshot.get(i) == now[i]}
    print(f"\nsnapshot {SNAPSHOT.name}: {len(same)} of {len(snapshot)} ids match", end="")
    print(f", {len(now)} equivalent today")
    for mutant_id in sorted(set(snapshot) - same):
        now_status = status.get(mutant_id, "gone")
        print(f"  only in snapshot: {mutant_id} ({snapshot[mutant_id]}, now {now_status})")
    for mutant_id in sorted(set(now) - same):
        print(f"  new today: {mutant_id} ({now[mutant_id]})")

    print("\nscore per layer:")
    for layer_score in scores:
        print(f"  {layer_score}")
        _print_unscored(layer_score.layer)
    return 0 if all(s.passes for s in scores) else BELOW_BAR


if __name__ == "__main__":
    sys.exit(main())
