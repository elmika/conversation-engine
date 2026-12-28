# CLAUDE.md

`.notes/` is gitignored and holds private architecture references. Read `.notes/architecture.md`
at the start of any session involving architecture decisions.

Domain terms are in `docs/GLOSSARY.md`: use them in specs, issues, code and UI copy. Decisions are in
`docs/adr/`: read the relevant ADR before changing what it covers, and flag any conflict with it.

## Project

Learn with AI (repo `conversation-engine`, see ADR 0006): a FastAPI + LLM (OpenAI, Anthropic) learning platform with a
Next.js frontend (`frontend/`, BFF proxy) and a hexagonal backend (`app/`) in four layers, lowest
first: Chat, Identity, Learning, School (ADR 0011).

- Everything runs in Docker. There's no local Python or Node. `make help` lists the tasks.
- Prompts live in `prompts/*.md` and are upserted into SQLite on every startup, so admin-UI edits
  are overwritten on restart. See `docs/prompts.md`.
- Learner section files (`sections/<tag>/<user_id>.md`) are runtime state. A missing one raises,
  they hold only the *current* state, and they never hold shared templates. Load the
  `learning-section-files` skill before adding a `{{tag}}` to a prompt or building a per-session view.
- Adding a learning rule or use case: copy the shape in `docs/reference-use-case.md`.

## Gates

- **Factory-setup sprint:** training branches PR into `factory-setup`. The user pushes and opens
  the PR: commit, and leave the PR body in a file. Report status and leave the merge decision to
  the user. Proving a check with planted violations: follow `docs/agents/planted-gate.md`.
  Small retro fixes go on the same branch and into the same PR, with an `Outcome:` line under its
  `Decision (<user>)` line naming them.
- A user-facing change isn't done until the real flow has run against `make up`, not just the unit
  tests. Say what was exercised and what wasn't. Details are in the `verification-gate` skill.
- **Updating `docs/features.md` is mandatory as the last step of any task that touches
  user-facing behaviour.**
- A backend API change also updates `docs/openapi.yml` and `docs/postman_collection.json`
  (`api-docs` skill).

Mechanical rules are hooks (`.claude/hooks/`, and `scripts/git-hooks/pre-push`, which runs ruff as CI
does; install once with `make hooks`), tested in `tests/test_claude_hooks.py`.

### Who reviews what

The highest tier that any part of a change touches decides for the whole PR. If you're unsure, go one
tier up. The PR body names the tier and the reason. The user merges every PR, whatever its tier.
An agent reviewing a PR follows `docs/agents/review-checklist.md`.

**Tier 1: the user reviews it.** Ask before you start, and the user reads those parts of the diff
before the merge.
- **Money:** spend caps, model choice, anything that raises the cost per Session.
- **Users:** any change to consent code or text, identity, learner data, who can see what.
- **Production:** deploys, `fly.toml`, production settings.
- **Credentials:** keys, tokens, `.env`, permissions.
- **Irreversible:** deleting or migrating stored data, or an API change that breaks callers.
- **Direction:** a new or changed ADR, a glossary term, scope that the ticket doesn't have.
- **Rules:** `CLAUDE.md`, hooks, skills, CI, lint limits, layer contracts (new or stricter checks
  too), and editing, weakening or removing an existing test.
- **Teaching:** every change under `prompts/`, until scored evals cover it.

**Tier 2: an agent reviewer is enough.** A fresh session that didn't build the change reviews it. The
user reads the summary, not the diff.
- New behaviour inside an approved ticket, bug fixes, refactors, new tests.
- A finding marked "must fix" is fixed, or the user decides.

**Tier 3: green checks are enough.**
- Typos, comments and docs that change no rule, decision or term.
- Patch updates of dependencies, if CI is green.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (`elmika/conversation-engine`, via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`
(plus `bug`/`enhancement`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context, all under `docs/`. See `docs/agents/domain.md`.
