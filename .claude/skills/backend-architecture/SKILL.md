---
name: backend-architecture
description: "Hexagonal backend layout (app/api, application, domain, infra, identity, learning), the layer model (Chat, Identity, Learning, School, each with domain/application/infra rings), dependency injection, ports, transaction rules (never nest uow_factory, BEGIN IMMEDIATE), adding an LLM provider and the consent-screen rule, sync-endpoint and SSE conventions, settings knobs. Use when editing anything under app/ or tests/."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

## Backend Architecture

The app uses hexagonal (ports & adapters) architecture, in the layers and rings described under
"Layer model" below:

```
app/
├── main.py            # Entrypoint and composition root: wires infra, injects into app.state via lifespan
├── settings.py        # Pydantic-settings; reads .env
├── api/               # HTTP edge (FastAPI), not a layer
│   ├── routes.py      # Thin routes; still holds some Depends providers (recorded exemptions, below)
│   ├── onboarding_routes.py  # Creates User, Consent, Learner, Course; consent and user status
│   ├── dependencies.py  # The per-request composition root: Depends providers, settings, services, the gates
│   ├── schemas.py     # Request/response Pydantic models
│   └── middleware.py  # Adds request_id, logs endpoint + latency
│                      # ── Chat: its rings sit at the top of app/ ──
├── domain/            # Chat domain ring (no learning-specific vocabulary)
│   ├── prompt_template.py  # {{tag}} rendering: file sections + {{time:*}} — render_instructions()
│   ├── model_registry.py   # Static registry of supported models (OpenAI + Anthropic), each tagged with a `provider`
│   ├── history.py     # trim_history(): caps context by turns/tokens before LLM calls
│   ├── entities.py    # Domain entities
│   └── value_objects.py    # ConversationId, PromptSlug
├── application/       # Chat application ring
│   ├── ports.py       # LLMPort, ConversationRepo, UnitOfWork, SlotResolver, LearningFlowPort (Protocols)
│   ├── use_cases.py   # chat(), stream_chat()
│   └── services.py    # ConversationService: orchestrates history + LLM + persistence
├── infra/             # Chat infra ring
│   ├── llm_openai.py / llm_anthropic.py  # LLMPort adapters: retries, timeouts, error mapping
│   ├── llm_router.py  # RoutingLLMAdapter: dispatches by model_registry's `provider` field
│   ├── slot_resolver_files.py  # FileSlotResolver: Chat's default SlotResolver
│   ├── logging.py     # Structured JSON logging setup
│   └── persistence/   # SQLite via sync SQLAlchemy: db.py (engine, Base), models.py, repos, UnitOfWork
├── identity/          # Identity: Users and their Consents
│   ├── domain/        # user.py: User, Consent, and every rule about accepting one
│   ├── application/   # users.py: UserRepo port, IdentityService
│   └── infra/         # models.py (own DeclarativeBase: users, consents, the old consent_records), repo_user.py
└── learning/          # Learning
    ├── domain/        # Pure rules: learner (Learner, Course, TutorEngine), onboarding (missing steps),
    │                  #   session, framing, setup_flow, lesson_flow, objective_guard,
    │                  #   session_length, closure_continuation, framing_answer_check
    ├── application/   # onboarding (LearnerRepository port, OnboardingService),
    │                  #   flow_orchestrator (the LearningFlowPort adapter), setup_completion,
    │                  #   session_summary, progress_synthesis, session_repository
    └── infra/         # models.py (own DeclarativeBase: learners, courses, learner_courses), repo_learner.py,
                       #   summary_snapshot (JSON files under sections/summaries/)
```

### Layer model

[ADR 0011](../../../docs/adr/0011-four-layers-each-with-its-own-rings.md) is the source; this is the working
summary. Four layers, lowest first; a layer may use the layers below it and never knows the ones above:

| Layer | What it is | Code |
|---|---|---|
| **Chat** | Anonymous conversation engine: conversations, prompts, model calls, spend ceilings. Knows an owner only as an opaque `user_id` | `app/domain/`, `app/application/`, `app/infra/` |
| **Identity** | A person behind that id: User, Consents (later accounts, login) | `app/identity/` |
| **Learning** | Learner, Course, Session, Setup, Tutor Engines | `app/learning/` |
| **School** | Not built: teachers, curricula, cohorts | — |

The API (`app/api/`) and `app/main.py` are the outer edge, not a layer, and the only composition root.

**Rings**, inner to outer, inside every layer that has behaviour: `domain` (pure rules, no framework,
no IO), `application` (ports, use cases, services that orchestrate), `infra` (adapters). Sorting rule:
code that only drives ports, with no framework, database, file or network access of its own, is
application; code that touches one of those directly is infra. A layer gets a ring folder only when it
has code for it.

**The rules**, enforced by import-linter contracts in `pyproject.toml` (`make check-layers`, a CI
step, and the `guard_edits.py` hook before each edit under `app/`):
- A lower layer never imports a higher one (API edge → Learning → Identity → Chat).
- A ring never imports an outer ring of its own layer.
- A layer imports a lower layer's `domain` and `application`, never its `infra`. Concrete adapters
  are wired in `app/main.py` or a `Depends` provider in `app/api/dependencies.py`.
- A route module (`app/api/*routes*.py`) imports no layer's `infra` (`route-infra`): it takes an
  application service as a `Depends` parameter. Its `ignore_imports` are the imports `routes.py` and
  `onboarding_routes.py` had when the contract came in, frozen by `tests/test_route_contract.py`;
  a new route file goes into its `source_modules`.
- Every `domain` ring imports no framework and does no IO, and imports only `domain` rings.
- Every file under `app/` sits in a known folder (in Identity and Learning: inside a ring), and every
  folder has an `__init__.py` (import-linter silently skips one without).

**A higher layer calls a lower one directly**, through the lower layer's application ring (Learning
asks Identity whether a User has consented). **A gate on a lower layer stays at the edge**: Chat can't
know Identity or Learning, so the two checks before a conversation is created stay in the API
(`app/api/dependencies.py`): `require_consent` (403), and `require_available_tutor` (501 for an Agent
Course, whose Tutor doesn't exist yet).

**How Chat reaches Learning without importing it:** through a port in Chat's application ring, same
pattern as `LLMPort`/`ConversationRepo`. `LearningFlowPort` (`app/application/ports.py`) declares the
seam; `LearningFlowOrchestrator` (`app/learning/application/flow_orchestrator.py`) implements it;
`get_conversation_service` (today in `routes.py`, a recorded exemption) wires the concrete adapter
into `ConversationService`'s constructor. `NullLearningFlow`
(`ports.py`) is Chat's own default (every conversation is a flat, phase-less prompt), the same
guarantee `FileSlotResolver` gives `SlotResolver`. `tests/test_null_learning_flow.py` boots Chat with
only those defaults and holds a conversation. Every new hook from a higher layer into Chat follows
this shape: a port in `ports.py` with a simple default in Chat, a concrete adapter above.

### Key design decisions

**Dependency injection via `app.state` + FastAPI `Depends`:** `main.py`'s `lifespan()` is the composition root for process-lifetime infra — it creates `Settings` and wires `app.state.llm` to a `RoutingLLMAdapter` (`OpenAILLMAdapter` + `AnthropicLLMAdapter`, dispatched by the model slug's `provider` in `model_registry.py`). Per-request dependencies are built by `Depends(...)` provider functions, since they need a request-scoped DB session. `api/dependencies.py` is the per-request composition root: `get_settings`, `get_identity_service`, `get_onboarding_service`, and the gates `require_consent` and `require_available_tutor`. A new provider goes there. The providers still in `api/routes.py` (`get_uow_factory`, `get_conversation_service` and the others that build `uow_factory`, `PromptRepo`, `ConversationService` and `LearningFlowOrchestrator`) are recorded exemptions of the `route-infra` contract, not a pattern to copy. Nothing is constructed inside a use case.

**Ports (Protocols):** `LLMPort`, `ConversationRepo`, `UnitOfWork`, `SlotResolver`, and `LearningFlowPort` in `ports.py` are Python `Protocol` classes. The service layer depends only on these; the test suite injects fakes/mocks.

**ConversationService** (`application/services.py`) is the main orchestrator. It owns the transaction logic: for non-streaming, everything (persist user msg → call LLM → persist assistant msg + run) commits atomically. For streaming, setup commits immediately; the route calls `service.persist_stream_result()` after consuming the stream.

**History trimming:** Before each LLM call on existing conversations, `domain/history.py::trim_history()` caps history by `max_history_turns` and `max_history_tokens` (configured in `Settings`). This prevents context overflow and cost explosion.

**Sync SQLAlchemy with async HTTP:** The HTTP layer is async, but SQLAlchemy uses a sync engine. DB work runs in worker threads via `asyncio.to_thread()` in routes to avoid blocking the event loop.

**Never nest `uow_factory()`:** a `LearningFlowPort` method (or anything else that might run inside an already-open `ConversationService` transaction) must accept and reuse the caller's `uow` rather than opening a fresh one via `self._uow_factory()`. A second `BEGIN` on the same connection can deadlock — confirmed against the test suite's shared `StaticPool` connection (2026-09-17), where it silently hung the entire pytest run rather than failing fast.

**SQLite transactions must open `BEGIN IMMEDIATE`, not a plain deferred `BEGIN`:** any transaction that reads before it writes (the common case — e.g. `session.get()` then mutate) only takes a read lock at a deferred `BEGIN`; if another connection commits in between, this connection's later write-lock upgrade is a non-retryable `SQLITE_BUSY` — the busy handler is never invoked, no `busy_timeout` helps. Confirmed by reproducing it with raw `sqlite3` outside SQLAlchemy entirely (2026-09-29): 10 concurrent writers failed 9/10, instantly, regardless of `busy_timeout`. `app/infra/persistence/db.py`'s `_sqlite_explicit_begin` issues `BEGIN IMMEDIATE` for exactly this reason — don't revert it to `BEGIN` for a perceived read-concurrency win without re-reading that comment.

**Adding a new LLM provider:** implement `LLMPort` (see `OpenAILLMAdapter`/`AnthropicLLMAdapter` for the shape — retry loop, error mapping, `complete`/`stream`), tag every one of its models with `"provider": "<name>"` in `model_registry.py`, and register the adapter instance in `RoutingLLMAdapter`'s provider map (`app/infra/llm_router.py`, wired in `main.py`). Every call site keeps depending on a single `LLMPort` — the routing is invisible above `app.state.llm`. **Moving any prompt to a provider not already named on the consent screen is a consent change, not just a model change:** update the "Your messages are sent to …" sentence in `frontend/components/ConsentScreen.tsx` (and its description in `docs/features.md`) in the same change. It went stale silently on 2026-09-30 when `course-outline-proposal` moved to Claude, and was only caught by the browser QA run on 2026-10-29. Generating that sentence from the configured models (derived provider list, recorded per consent, 409 on a stale screen) was built and rejected on 2026-10-29 as overkill for a pilot with one hand-reviewed consent text — keep it a manual edit.

**Synchronous endpoints by default:** Backend endpoints must be synchronous by default — they complete their work and return the final result (200/201/204) before closing the connection. Async patterns (`BackgroundTasks`, task queues, `202 Accepted` with deferred processing) are only acceptable when there is an explicit use case that requires it (e.g. SSE streaming for LLM responses). Never introduce an async workflow speculatively or for performance reasons alone — the added complexity must be justified by a concrete requirement.

**SSE streaming shape:** Three event types — `meta` (conversation_id, model, slug), `chunk` (delta text), `done` (full message + timings, or `error` field on failure). Streaming routes always emit a terminal `done` event so clients never hang.

**Prompts:** stored in SQLite, seeded from `prompts/*.md` on startup (see "Prompt system" above) — there is no in-code prompt dict. The `default_prompt_slug` setting controls the fallback when a conversation has no prompt bound.

### Settings (key knobs)
| Setting | Default | Purpose |
|---|---|---|
| `default_model` | `gpt-4.1` | Model used for conversations |
| `wrap_up_model` | `gpt-5.6-luna` | Model used to synthesise progress at session end |
| `default_tutor_engine` | `scripted` | Default Tutor Engine (`scripted` or `agent`) of a Learner whose invite link names none |
| `max_input_chars` | 32,000 | Input validation guard |
| `max_output_tokens` | 4,096 | Output cap |
| `request_timeout_s` | 60 | OpenAI call timeout |
| `max_retries` | 2 | Retry count with backoff |
| `max_history_turns` | 20 | History trim by turn count |
| `max_history_tokens` | 100,000 | History trim by token estimate |
| `database_url` | `sqlite:///./data/chat.db` | Persistence (override with env var) |

**FastAPI optional request body:** If an endpoint accepts a Pydantic body where all fields have defaults (callers may omit the body entirely), declare it as `body: MyModel = Body(default_factory=MyModel)`. Without this, FastAPI treats the body as required and returns a 422 when the client sends no body.
