# CLAUDE.md

`.notes/` is gitignored and holds private architecture references. Read `.notes/architecture.md`
at the start of any session involving architecture decisions.

## Project

Conversation Engine / SkillForge: a FastAPI + LLM (OpenAI, Anthropic) learning platform with a
Next.js frontend (`frontend/`, BFF proxy) and a hexagonal backend (`app/`). A lower layer never
imports a higher one (L1a ⊂ L1b ⊂ L2 ⊂ API).

- Everything runs in Docker. There's no local Python or Node. `make help` lists the tasks.
- Prompts live in `prompts/*.md` and are upserted into SQLite on every startup, so admin-UI edits
  are overwritten on restart. See `docs/prompts.md`.
- Learner section files (`sections/<tag>/<user_id>.md`) are runtime state. A missing one raises,
  they hold only the *current* state, and they never hold shared templates. Load the
  `learning-section-files` skill before adding a `{{tag}}` to a prompt or building a per-session view.

## Gates

- **Factory-setup sprint:** training branches open their PR against `factory-setup`
  (`gh pr create --base factory-setup`), never against `main`. Don't use `make merge`, which targets `main`.
- `main` only changes through a PR (`make merge BRANCH=<branch>`). Never call a branch "ready to
  merge": report status and leave the merge decision to the user.
- Run `make format` before pushing. CI fails on unformatted code.
- A user-facing change isn't done until the real flow has run against `make up`, not just the unit
  tests. Say what was exercised and what wasn't. Details are in the `verification-gate` skill.
- **Updating `docs/features.md` is mandatory as the last step of any task that touches
  user-facing behaviour.**
- A backend API change also updates `docs/openapi.yml` and `docs/postman_collection.json`
  (`api-docs` skill).

`.claude/hooks/` enforces the mechanical rules: no destructive git commands, no commits on `main`,
no manifest without its lockfile, no `fly deploy` from a dirty tree, no hand-written `sections/`
files, no upward layer imports, no smooth streaming scroll.

## Agent skills

### Issue tracker

Issues live in GitHub Issues (`elmika/conversation-engine`, via `gh`). See `docs/agents/issue-tracker.md`.

### Triage labels

Default vocabulary: `needs-triage`, `needs-info`, `ready-for-agent`, `ready-for-human`, `wontfix`
(plus `bug`/`enhancement`). See `docs/agents/triage-labels.md`.

### Domain docs

Single-context, all under `docs/`. See `docs/agents/domain.md`.
