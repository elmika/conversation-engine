---
name: backend-architecture
description: "Hexagonal backend layout (app/api, application, domain, learning, infra), the L1a/L1b/L2 layer model, dependency injection, ports, transaction rules (never nest uow_factory, BEGIN IMMEDIATE), adding an LLM provider and the consent-screen rule, sync-endpoint and SSE conventions, settings knobs. Use when editing anything under app/ or tests/."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

## Backend Architecture

The app uses hexagonal (ports & adapters) architecture with four layers:

```
app/
├── main.py            # Entrypoint: wires infra, injects into app.state via lifespan
├── settings.py        # Pydantic-settings; reads .env
├── api/               # HTTP layer (FastAPI) — Layer API
│   ├── routes.py      # Thin routes: validate input, call service, format response/SSE
│   ├── schemas.py     # Request/response Pydantic models
│   └── middleware.py  # Adds request_id, logs endpoint + latency
├── application/       # Business logic (no infra imports)
│   ├── ports.py       # Interfaces: LLMPort, ConversationRepo, UnitOfWork, LearningFlowPort (Protocols) — Layer 1a
│   ├── use_cases.py   # Pure functions: chat(), stream_chat() — Layer 1a
│   └── services.py    # ConversationService: orchestrates history + LLM + persistence — Layer 1b
├── domain/            # Core, generic domain — Layer 1a (no learning-specific vocabulary)
│   ├── prompt_template.py  # {{tag}} rendering: file sections + {{time:*}} — render_instructions()
│   ├── model_registry.py   # Static registry of supported models (OpenAI + Anthropic), each tagged with a `provider`
│   ├── history.py     # trim_history(): caps context by turns/tokens before LLM calls
│   ├── entities.py    # Domain entities
│   └── value_objects.py    # ConversationId, PromptSlug
├── learning/           # Learning-platform logic — Layer 2 (see "Layer model" below)
│   ├── domain/        # Pure learning rules, importing only app/domain/
│   ├── flow_orchestrator.py  # LearningFlowOrchestrator: the LearningFlowPort adapter
│   ├── setup_flow.py / lesson_flow.py   # phase → prompt-slug mapping (pure)
│   ├── objective_guard.py / session_length.py  # guard parsing, timing (pure)
│   ├── setup_completion.py   # "Let's start" → writes sections/{user,course}/<id>.md
│   ├── session_summary.py / progress_synthesis.py  # end-session summary + progress write
└── infra/             # Concrete adapters — Layer 1b
    ├── llm_openai.py  # OpenAILLMAdapter: wraps Responses API, handles retries/timeouts
    ├── llm_anthropic.py  # AnthropicLLMAdapter: wraps Messages API, same retry/timeout shape
    ├── llm_router.py  # RoutingLLMAdapter: dispatches to the right adapter by model_registry's `provider` field
    ├── slot_resolver_files.py  # FileSlotResolver: default SlotResolver, no Layer 2 knowledge
    ├── logging.py     # Structured JSON logging setup
    └── persistence/   # SQLite via sync SQLAlchemy
        ├── db.py      # Engine creation (StaticPool for tests)
        ├── models.py  # ORM: conversations, messages, runs tables
        └── repo_sqlalchemy.py  # ConversationRepo + UnitOfWork implementations
```

### Layer model

Three tiers, by product scale — full business-context version in the (gitignored, private)
`.notes/product-design.md`; this is the version every session and contributor sees regardless:

| Layer | What it is | Infra | Code |
|---|---|---|---|
| **L1** | Generic chat engine — reusable for any conversational product | FastAPI + LLM adapter | `app/api/`, `app/application/`, `app/domain/`, `app/infra/` |
| **L2** | Learning platform — lessons, setup, courses | Markdown section files | `app/learning/` |
| **L3** | School (not built) — teachers, curricula, cohorts | DB, multi-tenant | — |

L1 is split further, by **I/O purity, not genericity** — both halves are still generic, neither
knows what a "lesson" is:
- **L1a** — pure, no I/O: `app/domain/`, `app/application/ports.py`, `app/application/use_cases.py`.
- **L1b** — touches infra (DB, LLM calls) but is still generic: `app/application/services.py`, `app/infra/`.

**The rules**, enforced by import-linter contracts in `pyproject.toml` (`make check-layers`, a CI
step, and the `guard_edits.py` hook before each edit under `app/`):
- A lower layer never imports from a higher one (L1a ⊂ L1b ⊂ L2 ⊂ API).
- `app/domain/` and `app/learning/domain/` import no framework and do no IO.
- `app/learning/domain/` imports only `app/domain/`.
- Every file under `app/` sits in a known folder, and every folder has an `__init__.py`
  (import-linter silently skips one without).

**How L1b reaches L2 without importing it:** through a port, same pattern as `LLMPort`/`ConversationRepo`.
`LearningFlowPort` (`app/application/ports.py`, L1a) declares the seam; `LearningFlowOrchestrator`
(`app/learning/flow_orchestrator.py`, L2) implements it; `routes.py` wires the concrete adapter into
`ConversationService`'s constructor. `NullLearningFlow` (`ports.py`) is the trivial default — every
conversation is treated as a flat, phase-less prompt — proving `ConversationService` can run with
zero Layer 2 knowledge bound, the same guarantee `FileSlotResolver` gives `SlotResolver`. A future
L3 concept would follow this exact shape: a new port in `ports.py`, a concrete adapter above L2.

### Key design decisions

**Dependency injection via `app.state` + FastAPI `Depends`:** `main.py`'s `lifespan()` is the composition root for process-lifetime infra — it creates `Settings` and wires `app.state.llm` to a `RoutingLLMAdapter` (`OpenAILLMAdapter` + `AnthropicLLMAdapter`, dispatched by the model slug's `provider` in `model_registry.py`). Per-request dependencies (`uow_factory`, `PromptRepo`, `ConversationService`, `LearningFlowOrchestrator`) are built in `api/routes.py` via `Depends(...)` provider functions (`get_uow_factory`, `get_conversation_service`, etc.), since they need a request-scoped DB session. Nothing is constructed inside a use case.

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
| `max_input_chars` | 32,000 | Input validation guard |
| `max_output_tokens` | 4,096 | Output cap |
| `request_timeout_s` | 60 | OpenAI call timeout |
| `max_retries` | 2 | Retry count with backoff |
| `max_history_turns` | 20 | History trim by turn count |
| `max_history_tokens` | 100,000 | History trim by token estimate |
| `database_url` | `sqlite:///./data/chat.db` | Persistence (override with env var) |

**FastAPI optional request body:** If an endpoint accepts a Pydantic body where all fields have defaults (callers may omit the body entirely), declare it as `body: MyModel = Body(default_factory=MyModel)`. Without this, FastAPI treats the body as required and returns a 422 when the client sends no body.
