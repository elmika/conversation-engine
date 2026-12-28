.PHONY: e2e hooks merge up down build test test-backend mutation test-frontend test-watch check-layers lint typecheck format backup usage help deploy deploy-backend deploy-frontend fly-stop fly-start

IMAGE := conversation-engine
# What `make lint` checks: tracked files, plus new ones git doesn't ignore.
LINT_FILES := git ls-files --cached --others --exclude-standard
# One-off frontend commands. --no-deps: the frontend service depends on api, which would start the
# development API on the real data/ and leave it running (#74).
FRONTEND_RUN := docker compose run --rm --no-deps frontend

help:
	@grep -E '^[a-zA-Z_-]+:.*?## .*$$' $(MAKEFILE_LIST) | awk 'BEGIN {FS = ":.*?## "}; {printf "  %-20s %s\n", $$1, $$2}'

up: ## Start both services with hot-reload (detached)
	docker compose up -d
	echo "The frontend is at http://localhost:3000, the API at http://localhost:8000."

down: ## Stop all services
	docker compose down

build: ## Build backend and frontend images (used by docker compose up)
	docker compose build

logs: ## Follow logs for both services
	docker compose logs -f

test: test-backend test-frontend ## Run all tests

# TRACKED_FILES: git in the container can see an empty index while the host replaces it (#99).
test-backend: ## Run backend tests on the working tree (T=tests/test_chat.py for a subset; mounted, the build only refreshes deps)
	docker build -t $(IMAGE) . -q
	docker run --rm -v "$(CURDIR)":/src -w /src -e PYTHONDONTWRITEBYTECODE=1 \
		-e TRACKED_FILES="$$(git ls-files)" \
		-e GIT_CONFIG_COUNT=1 -e GIT_CONFIG_KEY_0=safe.directory -e GIT_CONFIG_VALUE_0='*' \
		$(IMAGE) python -m pytest -q -p no:cacheprovider $(T)

mutation: ## Mutation-test app/learning/ and app/identity/ (scope: [tool.mutmut]) and score each against the 85% bar; the last line gives the result
	@IMAGE=$(IMAGE) ./scripts/mutation.sh

test-frontend: ## Run frontend tests (first brings node_modules in line with the lockfile)
	$(FRONTEND_RUN) sh -c 'pnpm install --frozen-lockfile --ignore-scripts --config.confirm-modules-purge=false && pnpm test'

e2e: ## Run the browser tests (Playwright) on a throwaway stack with a fake LLM; report in e2e-output/; the last line gives the result
	./scripts/e2e.sh

test-watch: ## Run frontend tests in watch mode
	$(FRONTEND_RUN) pnpm test:watch

smoke: ## Live smoke test of the course-session lifecycle (needs `make up` + real OPENAI_API_KEY; makes real LLM calls)
	python3 scripts/smoke_lesson_lifecycle.py

smoke-openai: ## Live smoke test of the OpenAI Responses API shape (needs local OPENAI_API_KEY + `pip install openai`; bypasses Docker/the app; makes a real LLM call)
	python3 scripts/smoke_openai_direct.py

check-keys: ## Verify OPENAI/ANTHROPIC API keys in .env are accepted and in sync with the api container (free, no tokens)
	python3 scripts/check_api_keys.py

check-models: ## List provider models not yet in model_registry.py / pricing.py, and registered ones no longer served (free, no tokens)
	python3 scripts/check_new_models.py

usage: ## Show token usage per run (last 20), ordered by most recent
	@sqlite3 -column -header data/chat.db \
		"SELECT created_at, prompt_slug, model, input_tokens, output_tokens, (input_tokens + output_tokens) AS total_tokens FROM runs ORDER BY created_at DESC LIMIT 20"

backup: ## Backup the SQLite database to data/backups/ with a timestamp
	mkdir -p data/backups
	@ts=$$(date +%Y%m%d-%H%M%S); sqlite3 data/chat.db .dump > data/backups/chat-$$ts.sql && echo "Backup saved to data/backups/chat-$$ts.sql"

check-layers: ## Enforce the layer contracts in pyproject.toml (import-linter) and the known folders
	docker build -t $(IMAGE) . -q
	docker run --rm -v "$(CURDIR)":/src -w /src $(IMAGE) python scripts/check_layers.py

lint: ## Run ruff (with fix-it hints), the file-length check (.py and frontend .ts/.tsx), the doc-reference check, ruff's format check (Python blocks in Markdown too) the frontend's ESLint and the type check on the working tree, new files included (mounts the repo into the images)
	$(LINT_FILES) | docker run --rm -i -v "$(CURDIR)":/src -w /src $(IMAGE) python scripts/lint.py --tracked-stdin
	$(LINT_FILES) | docker run --rm -i -v "$(CURDIR)":/src -w /src $(IMAGE) python scripts/check_doc_refs.py --tracked-stdin
	docker run --rm -v "$(CURDIR)":/src -w /src $(IMAGE) python -m ruff format --check .
	$(FRONTEND_RUN) sh -c 'pnpm install --frozen-lockfile --ignore-scripts --config.confirm-modules-purge=false && pnpm lint'
	@$(MAKE) --no-print-directory typecheck

typecheck: ## Type-check the trees in [tool.mypy] with mypy, and check that the ignored errors only go down ([tool.typecheck.ignores]); the last part of `make lint`
	docker build -t $(IMAGE) . -q
	$(LINT_FILES) | docker run --rm -i -v "$(CURDIR)":/src -w /src $(IMAGE) python scripts/typecheck.py --tracked-stdin

format: ## Run ruff formatter on the working tree (mounts the repo into the image)
	docker run --rm -v "$(CURDIR)":/src -w /src $(IMAGE) python -m ruff format .

hooks: ## Install the repo's git hooks (pre-push blocks direct pushes to main); new branches track only a same-named remote
	git config core.hooksPath scripts/git-hooks
	git config branch.autoSetupMerge simple

merge: ## Merge BRANCH into main via a GitHub PR once its CI passes (merge commit, like --no-ff)
	@test -n "$(BRANCH)" || { echo "usage: make merge BRANCH=<branch>"; exit 1; }
	git fetch origin
	@git merge-base --is-ancestor origin/main $(BRANCH) || { \
		echo "$(BRANCH) is behind main. Update it first: git checkout $(BRANCH) && git merge origin/main"; \
		exit 1; }
	git push -u origin $(BRANCH)
	@gh pr view $(BRANCH) --json state -q .state 2>/dev/null | grep -q OPEN || \
		gh pr create --base main --head $(BRANCH) --fill
	@# SonarCloud only starts once the PR exists: wait (up to ~3 min) for its check to register,
	@# so --watch below doesn't finish on the CI checks alone and leave the merge blocked.
	@for i in $$(seq 1 36); do \
		gh pr checks $(BRANCH) 2>/dev/null | grep -q "SonarCloud Code Analysis" && break; sleep 5; done
	gh pr checks $(BRANCH) --watch --fail-fast
	gh pr merge $(BRANCH) --merge
	git checkout main && git pull --ff-only

deploy-backend: ## Deploy the API to Fly.io (app: learning-platform, config: fly.toml)
	fly deploy -c fly.toml

deploy-frontend: ## Deploy the frontend to Fly.io (app: skillforge-web, config: frontend/fly.toml)
	cd frontend && fly deploy

deploy: deploy-backend deploy-frontend ## Deploy both API and frontend to Fly.io

fly-stop: ## Scale both Fly apps to 0 machines (stops compute billing; app/volume/DNS stay intact)
	fly scale count 0 -a learning-platform --yes
	fly scale count 0 -a skillforge-web --yes

fly-start: ## Scale both Fly apps back to 1 machine
	fly scale count 1 -a learning-platform --yes
	fly scale count 1 -a skillforge-web --yes
