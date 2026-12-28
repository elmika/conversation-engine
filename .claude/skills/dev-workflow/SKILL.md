---
name: dev-workflow
description: "Commands for running, testing, linting, formatting, CI, locked dependencies, merging into main and environment setup in this Docker-only repo, plus how to diagnose a hung stack (OOM) or flaky frontend tests. Use when running tests, adding a dependency, changing CI, preparing a PR, or when the stack or tests behave strangely."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

## Commands

> **No local Python or Node.js required** — everything runs in Docker.

A `Makefile` wraps the most common tasks — run `make help` to list them. The raw Docker commands are documented below for cases that need more control (e.g. running a single test file).

**Start both services (hot-reload):**
```bash
make up
# API  → http://localhost:8000
# UI   → http://localhost:3000
```

Both `app/` and `prompts/` are volume-mounted and uvicorn runs with `--reload`, so backend changes take effect immediately without a rebuild. A rebuild (`make build`) is only needed when dependencies change (`pyproject.toml` + `uv.lock`) or the Dockerfile itself changes.

**Backend tests:**
```bash
make test-backend
make test-backend T=tests/test_claude_hooks.py   # a file, a node id, or `-k expr`
```

`make test-backend` runs pytest on the mounted working tree, so a rebuild is only needed after a
dependency or Dockerfile change. The image has git and jq, so the hook tests
(`tests/test_claude_hooks.py`) run there too, not just in CI.

**Mocking after a refactor:** `unittest.mock.patch("module.function", ...)` binds at call time — it
patches the name in whichever module's namespace actually calls it, not the module that originally
imported/defined it. When logic is extracted into a helper (e.g. into `app/domain/` or `app/learning/`)
and the caller starts going through that helper instead of calling the function directly, existing
`patch("app.application.services.the_function", ...)` targets silently stop taking effect — repoint
them at the helper's own module. This surfaced when extracting `render_instructions()`: tests patching
`app.application.services.render_prompt` broke silently until repointed to
`app.domain.prompt_template.render_prompt`.

**Frontend tests:**
```bash
make test-frontend                                                                 # all tests
make test-watch                                                                    # watch mode
docker compose run --rm --no-deps frontend pnpm test tests/lib/stream-parser.test.ts       # single file
```

**Add a frontend package:**
```bash
docker compose run --rm --no-deps frontend pnpm add <package>
docker compose run --rm --no-deps frontend pnpm add -D <package>
```

**Lint:**
```bash
make lint      # backend and frontend; also covers new files git doesn't ignore
make format
docker compose run --rm --no-deps frontend pnpm lint   # ESLint alone
```
Frontend lint is ESLint 9 with a flat config (`frontend/eslint.config.mjs`), not `next lint`
(deprecated in Next 15.5, gone in 16); `next build` skips it (`eslint.ignoreDuringBuilds`). It limits
`complexity` (10), `max-depth` (4) and `max-lines-per-function` (150), and keeps components off the
API (frontend-conventions skill). Frontend .ts/.tsx files (tests included) have a 300-line limit,
checked by `scripts/lint.py` with the Python one. Exemptions only shrink
(`tests/test_frontend_lint_contract.py`): a function over a limit when the rules came in carries
`// eslint-disable-next-line <rule> -- #<issue>`, and ESLint fails one that no longer suppresses
anything; remove it when you bring the function under the limit. Adding an exemption is Tier 1.

**Type check:** `make typecheck` (the last part of `make lint`) runs mypy on the trees in `[tool.mypy]`
(`app/`, `scripts/`, `.claude/hooks/`). Fix a new error in the code: guard the None, annotate the
variable, or use a second name. The errors `app/` had when the check came in carry
`# type: ignore[<code>]  # #<issue>` on their line, and `[tool.typecheck.ignores]` in `pyproject.toml`
holds the count per file, which only goes down: when you fix one, remove its ignore and lower the
count. Adding an ignore or raising a count is Tier 1.

**CI:** `.github/workflows/ci.yml` (GitHub Actions) runs on every push. Backend: `ruff check`,
`ruff format --check`, the type check, layer contracts, pytest. Frontend: `tsc --noEmit`, ESLint, Vitest, `next build`. Those two run Python/Node
directly on the runner, not Docker, so keep their Python/Node/uv versions in sync with the Dockerfiles.
E2E: `make e2e` (Playwright, fake LLM), which does use Docker.
The pre-push hook (below) runs these same ruff and type checks, so a failure stops the push
rather than turning the PR red. Fix with `make format && make lint`.
Branch protection requires checks by their exact job `name:` ("Backend (ruff + pytest)",
"Frontend (typecheck + vitest + build)", "SonarCloud Code Analysis"). Renaming or splitting a CI job
leaves the old required name unreported, so every PR waits forever, and admins aren't exempt. Update
the required checks in the same change: `gh api -X PATCH repos/elmika/conversation-engine/branches/main/protection/required_status_checks`.

**Dependencies are locked:** Python via `uv.lock` (uv; `[dependency-groups] dev` holds pytest/ruff),
frontend via `frontend/pnpm-lock.yaml`. Docker and CI install with `uv sync --locked` /
`pnpm install --frozen-lockfile --ignore-scripts` and fail on a stale lock, so a dependency change
must commit the updated lockfile. To add a Python package without local uv, use the dev image
(it ships uv): `docker run --rm -v "$PWD":/src -w /src conversation-engine uv add --no-sync <pkg>`,
then `make build`. GitHub Actions are pinned to
commit SHAs (tag in a trailing comment). SonarCloud flagged all three gaps (2026-10-30). Updates come
from Dependabot (`.github/dependabot.yml`): weekly PRs for actions, uv and npm (minor + patch grouped, each major on its own), 14-day cooldown.
Docker base images aren't covered. Bump those by hand, in sync with CI.

**Starting a branch:** `git fetch`, then `git switch -c <branch> --no-track origin/<base>`. Without
`--no-track` the new branch tracks `<base>`, and a plain `git push` from it targets the base branch.
The user's first push is then `git push -u origin <branch>`.

**Merging into `main`:** `main` is protected on GitHub. It only changes through a PR whose Backend,
Frontend and SonarCloud checks passed, the branch must be up to date with `main`, merges are merge commits
only, and admins aren't exempt. A local `git merge` + `git push origin main` is rejected. Use
`make merge BRANCH=<branch>`: it pushes, opens the PR, waits for CI, merges, and pulls `main`.
During the factory-setup sprint, PRs go to `factory-setup` instead and `make merge` is hook-blocked.
Claude can't push either (git guardrail): the user pushes, then Claude opens the PR with `gh pr create`.
`main` still moves during the sprint: Dependabot targets it (its config is read from `main` only), and fixes land
there. Before applying anything built on `main`, such as a Dependabot PR, run `git log origin/factory-setup..origin/main`:
if it lists commits, merge `origin/main` first. To apply a PR's commit, fetch it by SHA
(`git fetch origin pull/<n>/head`, then cherry-pick the SHA). A named local branch can't be deleted afterwards
(git guardrail).
**SonarCloud** (project `elmika_conversation-engine`, public, readable via its API without a token)
analyzes every PR through SonarCloud's Automatic Analysis, configured on sonarcloud.io, not in
this repo. Its quality gate (new code: A ratings, ≤3% duplication, hotspots reviewed) posts the
required "SonarCloud Code Analysis" check. It only runs on PRs, not on branch pushes. A false
positive is marked Safe/Accepted in the SonarCloud UI, with a reason, rather than worked around
in code.
`make hooks` (once per clone) installs `scripts/git-hooks/pre-push`, which blocks a direct push to
`main` locally with the same pointer and runs CI's ruff checks via `uvx` and its type check via
`uv run` (versions pinned in `uv.lock`, no Docker needed).

**Production build (both images):**
```bash
make build
```
**A hung stack is often an OOM kill, not an app bug:** if `/healthz` accepts the connection but never
answers and the API logs simply stop, check `docker inspect learning-platform-api-1 --format '{{.State.OOMKilled}}'`.
Docker Desktop's VM is ~6 GB. Image builds or the full test suite in extra containers next to a
running `make up` can get the uvicorn worker killed by the kernel. Uvicorn's `--reload` parent survives
and keeps port 8000 open, so nothing errors and nothing restarts. Fix: `docker compose restart api`.
Avoid heavy Docker jobs while a `make smoke` run or a live comparison is using the stack. Confirmed
2026-10-30, when it surfaced as a `make smoke` health-check timeout.
The same pressure shows up as flaky frontend tests, in unrelated components (seen in `PromptDialog`,
`ConversationList`) while other containers are busy. The cause was `findBy` and `waitFor` giving up after
their default 1 second, not only Vitest's 15s limit per test: `frontend/tests/setup.ts` now gives them 5s.
Before you debug a timeout in code you didn't touch, re-run `make test-frontend` with nothing else heavy
running. Confirmed 2026-10-31, cause corrected 2026-12-20.
Run heavy jobs (`make test`, `make mutation`, `make e2e`) one at a time, and stay in the turn until each
finishes: ending the turn can start the Stop gate's own test run next to it.
Keep Docker Desktop's window closed while tests run: it scans all volumes, and slowed the backend
suite from 70 s to over 270 s (2026-12-20). Check free disk space with `df -h`: `docker system df` ran
for over 2 minutes without finishing (2026-12-23).

**Environment:** Copy `.env.example` to `.env` and set `OPENAI_API_KEY`. Copy `frontend/.env.local.example` to `frontend/.env.local` (for local-only dev without Compose). Tests use `DATABASE_URL=sqlite:///:memory:` set in `tests/conftest.py`.
