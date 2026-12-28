# Four layers, each with its own rings

The backend is a stack of four layers, each one a product on its own: **Chat**, **Identity**, **Learning** and **School**. A layer may use the layers below it and never knows the ones above it.

- **Chat** is an anonymous conversation engine: conversations, messages, prompts, model calls, history, spend ceilings. It knows each conversation's owner only as an opaque id (`user_id` in code today), with no personal data. Later chat features (forks, comments on part of a reply, summaries) belong here.
- **Identity** puts a person behind that id: the User, their Consents, and later accounts, login and roles.
- **Learning** is the learning platform: Learner, Course, Session, Setup, the Tutor Engines.
- **School** (not built) is teachers, curricula and cohorts.

The names "Layer 1a" and "Layer 1b" are retired. The docs had come to use them for two different splits: one by product (anonymous chat vs. users) and one by I/O purity (core vs. adapters). Agents followed the second, and a rule like "one Consent per version" ended up with no right place to go. The product split is now the layers above; the purity split is the rings below.

**Each layer that has behaviour has the same three rings**, inner to outer: `domain` (pure rules, no framework, no IO), `application` (ports, use cases, services that orchestrate) and `infra` (adapters: persistence, LLM clients, files). A ring never imports an outer ring. Code that only drives ports, with no framework, database, file or network access of its own, is application. Infra is code that touches one of those directly. Chat keeps its current folders (`app/domain`, `app/application`, `app/infra`); Identity and Learning get `app/identity/` and `app/learning/`, each with the three ring folders. A layer gets a ring folder only when it has code for it. School gets nothing until it's built.

**Across layers:** a layer may import a lower layer's `domain` and `application`, never its `infra`. Concrete adapters are wired in one place.

**A higher layer calls a lower one directly.** Learning may call Identity through Identity's application ring. For example, the consent check before a Learner is created lives in a Learning application service that asks Identity whether the User has consented. We chose this over a check in the API (where onboarding's orchestration ended up, with no service to hold it) and over a Learning-owned port that Identity fills (cleaner, but indirection paid in advance for a School that doesn't exist yet). Because the call goes through Identity's application ring, never its `infra`, it can become such a port later without changing Learning's callers.

**A gate on a lower layer stays at the edge.** Chat sits below Identity and can't know about it, so the consent check before a conversation is created stays in the API (`require_consent`).

**The API and `app/main.py` are the outer edge, not a layer**: HTTP routes stay thin, and `app/main.py` and `app/api/dependencies.py` are the only composition root.

**Chat stays standalone, in the cheap sense.** Every place where a higher layer hooks into Chat goes through a port declared in Chat's application ring, with a simple default in Chat (as `NullLearningFlow` and `FileSlotResolver` are today). A test boots Chat with only those defaults and holds a conversation. We don't ship Chat as a separate app. The test keeps the boundary honest: "is this chat or not?" can be answered without knowing the rest of the app.

We chose this over one flat stack because the layers are where the product will grow (richer chat, real accounts, schools), and over a full hexagon per layer built up front because most layers don't need one yet. Naming all four now costs little; rings appear as code needs them.

## Consequences

- **Contracts** (`pyproject.toml`, `scripts/check_layers.py`, `make check-layers`):
  - One `layers` contract orders the layers: API edge, then Learning, Identity, Chat.
  - One `layers` contract with `containers` applies the rings `infra` → `application` → `domain` inside `app.identity` and `app.learning`. A new layer is one more container. Chat's rings get their own contract, since its folders sit at the top of `app/`.
  - A `forbidden` contract stops any layer importing a lower layer's `infra`. One exception: upper layers' infra may import `app/infra/persistence/transaction.py`, the one shared piece of persistence plumbing. They already share Chat's engine and its BEGIN IMMEDIATE.
  - The `pure-domain` contract covers every `domain` ring.
  - A `forbidden` contract keeps every `domain` ring importing only `domain` rings: its own layer's and lower layers'.
  - The `route-infra` contract stops a route module (`app/api/*routes*.py`) importing any layer's `infra`. The imports that were there when it came in are frozen as its `ignore_imports`, and `tests/test_route_contract.py` fails if the list grows.
  - The error messages restate this model and name the fix.
- **Moves, no behaviour change:**
  - The Consent code (`app/infra/persistence/repo_consent.py`, its model, and the `require_consent` check logic) moves to `app/identity/`. Today a Consent is one row per user id, with no versions and no User entity; both arrive with #47, in `app/identity/domain`.
  - `app/learning/` splits into its rings. Pure modules (`setup_flow`, `lesson_flow`, `objective_guard`, `session_length`, `closure_continuation`, `framing_answer_check`) go to `domain`; the orchestrator, setup completion, session summaries, progress synthesis and `session_repository` (it only drives Chat's UnitOfWork port) go to `application`; `summary_snapshot` (it reads and writes files) goes to `infra`.
  - Chat doesn't move.
- **Known debt:** setup_completion and progress_synthesis write section files directly from the application ring. Extract that behind a port when they're next changed.
- **[ADR 0007](0007-layers-share-an-id-never-a-foreign-key.md) is amended:** its "Layer 1" is now Chat plus Identity, and its "Layer 2" is Learning. The rule stays: layers share an id, never a foreign key. Its "glue lives above both" now applies only when the layer being gated is the lower one; otherwise the higher layer calls the lower one.
- **The one-Consent-per-version rule** (#47) is written in `app/identity/domain` (e.g. `User.accept(consent_version)`), with a database unique constraint as a backstop: two simultaneous requests can both pass the domain check, and the constraint rejects the second.
- **Docs:** the `backend-architecture` skill, `CLAUDE.md`'s layer line, `docs/reference-use-case.md` and the glossary use the four names. The glossary's **User** becomes Identity's view of a person; Chat knows only an opaque owner id.
- **Spend ceilings stay in Chat** ([ADR 0009](0009-agent-tutor-runs-on-the-claude-agent-sdk.md)). They key on the opaque owner id, so they need no Identity.
- **Open:** the frontend isn't covered. Today its BFF routes mix the layers under `/conversations/`. Decide when frontend work needs it.
