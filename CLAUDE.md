# CLAUDE.md

`.notes/` is gitignored and holds private architecture references. Read `.notes/architecture.md`
at the start of any session involving architecture decisions.

Domain terms are in `docs/GLOSSARY.md`: use them in specs, issues, code and UI copy. Decisions are in
`docs/adr/`: read the relevant ADR before changing what it covers, and flag any conflict with it.

## Project

Learn with AI (repo `conversation-engine`, see ADR 0006): a FastAPI + LLM (OpenAI, Anthropic) learning platform with a
Next.js frontend (`frontend/`, BFF proxy) and a hexagonal backend (`app/`) in four layers, lowest
first: Chat, Identity, Learning, School (ADR 0011). A layer never imports a higher one or a lower
one's `infra`, and inside each layer the rings run domain ⊂ application ⊂ infra, with every domain
ring pure: `make check-layers`.

- Everything runs in Docker. There's no local Python or Node. `make help` lists the tasks.
- Prompts live in `prompts/*.md` and are upserted into SQLite on every startup, so admin-UI edits
  are overwritten on restart. See `docs/prompts.md`.
- Learner section files (`sections/<tag>/<user_id>.md`) are runtime state. A missing one raises,
  they hold only the *current* state, and they never hold shared templates. Load the
  `learning-section-files` skill before adding a `{{tag}}` to a prompt or building a per-session view.
- Adding a learning rule or use case: copy the shape in `docs/reference-use-case.md`.

## Gates

- **Factory-setup sprint:** training branches PR into `factory-setup`. The user pushes and opens
  the PR (a hook blocks `git push`): commit, and leave the PR body in a file. Outside the sprint,
  `main` changes only through a PR (`make merge BRANCH=<branch>`). Report status and leave the
  merge decision to the user.
- A user-facing change isn't done until the real flow has run against `make up`, not just the unit
  tests. Say what was exercised and what wasn't. Details are in the `verification-gate` skill.
- **Updating `docs/features.md` is mandatory as the last step of any task that touches
  user-facing behaviour.**
- A backend API change also updates `docs/openapi.yml` and `docs/postman_collection.json`
  (`api-docs` skill).

Mechanical rules are hooks, tested in `tests/test_claude_hooks.py`: `.claude/hooks/` (PreToolUse
guards; PostToolUse ruff on each edited `.py`; a Stop gate that blocks ending a turn while the
tests of what changed are red) and `scripts/git-hooks/pre-push` (ruff, as CI runs it; install once with `make hooks`). The
PreToolUse hooks match text, not shell syntax, and a denial skips the whole command. Write a commit
message with the Write tool first, then run `git commit -F <file>` as its own command.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (`elmika/conversation-engine`, via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`
(plus `bug`/`enhancement`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context, all under `docs/`. See `docs/agents/domain.md`.
