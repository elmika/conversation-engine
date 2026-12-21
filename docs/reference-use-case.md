# Reference use case: keep going past Closure

Copy this shape when you add a learning rule or use case. It runs through Chat and Learning, two of
the four layers ([ADR 0011](adr/0011-four-layers-each-with-its-own-rings.md)). The rule lives in
Learning's `domain` ring, the steps around it in its `application` ring (the orchestrator), and
storage sits behind a repository.

Terms are in [GLOSSARY.md](GLOSSARY.md). Closure is an invitation to wrap up, not a cutoff: when the
learner answers it by asking to keep going, the Session gets more time and its next turn is Core.

## The interface: `after_turn`

`LearningFlowPort.after_turn(conversation_id)` in `app/application/ports.py`. The docstring there is
the full contract. In short:

- Call it once per turn, after the learner's message and the reply are stored.
- It returns nothing and never raises. A part that fails is logged and the rest still runs.
- It is safe on any conversation, and does nothing when nothing applies.
- Which checks run, and in what order, is internal.
- It makes blocking LLM calls, so run it off the event loop.
- It opens its own units of work, so never call it from inside an open one.

## Copy this shape

| Step | File | What it does | What it leaves out |
|---|---|---|---|
| 1. Entry (API edge) | `app/api/routes.py` | `append_conversation_turn_stream` stores the reply, then calls `service.after_turn` in a thread | Any check on whether this is a Session |
| 2. Service (Chat, application) | `app/application/services.py` | Passes the call to the port | Any learning term |
| 3. Orchestration (Learning, application) | `app/learning/application/flow_orchestrator.py` | `_keep_going_past_closure`: load the Session, ask the model what the learner meant, tell the Session, save | What keeping going means |
| 4. Rule (Learning, domain) | `app/learning/domain/session.py` | `Session.phase_at` and `Session.keep_going` | The clock, storage, the LLM |
| 5. Storage (Learning, application) | `app/learning/application/session_repository.py` | `get` and `save`, over Chat's `UnitOfWork` port | Any rule |

Step 3, without the text filter and the model call:

```python
session = self._sessions.get(conversation_id)
if session is None or session.phase_at(self._now()) is not Phase.CLOSURE:
    return
...
session.keep_going(self._now())
self._sessions.save(session)
```

## Why it is split this way

- **The domain object decides.** `keep_going` forgets that the Module Objective was met and extends
  the Session Length, as one change. No caller can do half of it. It raises `ValueError` if the
  Session isn't in Closure, so the rule holds even if a caller forgets to check.
- **State changes only through methods that hold a rule.** The properties are read-only.
- **Everything the rule needs is passed in**, including the time. So its tests need no fakes.
- **The model only judges what code can't know** (ADR 0002): did the learner ask to keep going? What
  happens next is the rule's business.
- **`save` writes only what changed**, so it can't undo a change made since `get`.
- **No unit of work stays open on purpose across the LLM call.** The repository opens one to load
  and another to save.
- **Already inside an open unit of work?** Don't call the repository. Build the Session from the
  record you hold with `session_from_record`, as `resolve_effective_prompt` does.
- **A rule that isn't about a Session stays out of `Session`.** Framing belongs to Setup, so its rule
  is a pure function in `app/learning/domain/framing.py`. Setup has no repository: the orchestrator
  reads and writes its turn count through the `UnitOfWork`.

## Tests, one kind per file

| What | File |
|---|---|
| The rule, with no fakes | `tests/test_session.py`, `tests/test_framing.py` |
| The repository, same suite for each adapter | `tests/test_session_repository.py` |
| The orchestration, with a fake LLM | `tests/test_closure_orchestration.py` |
| A failing check doesn't stop the others | `tests/test_after_turn_isolation.py` |
| The whole sequence, through the streaming route | `tests/test_after_turn_sequence.py` |

## Second shape: create an entity through an application service

Copy this one when a request creates something whose rules span layers. A Learner can only be made
for a User who has given Consent, so Learning asks Identity first. `IdentityService.create_user`
(`app/identity/application/users.py`) is the same shape inside Identity alone.

| Step | File | What it does | What it leaves out |
|---|---|---|---|
| 1. Entry (API edge) | `app/api/onboarding_routes.py` | `create_learner` runs `onboarding.create_learner` in a thread through `_create`, which answers the domain's refusals over HTTP: 409 `already_exists` with the existing Learner, 403 `consent_required`, 409 `awaiting_migration`, 422 `invalid_id` | Any check on Consent or on whether the Learner exists |
| 2. Wiring (API edge) | `app/api/dependencies.py` | `get_onboarding_service` builds the service with `SQLAlchemyLearnerRepo` and `IdentityService` | Any rule |
| 3. Service (Learning, application) | `app/learning/application/onboarding.py` | `OnboardingService.create_learner`: puts the id in its stored form (`entity_id`), picks the Default Tutor Engine (`choose_engine`), then runs `attempt` (ask Identity, load, ask the domain, `add`) through `settle_conflict` | What makes a Learner valid |
| 4. Lower layer (Identity, application) | `app/identity/application/users.py` | `IdentityService.consent_standing`: Learning calls Identity's application ring, never its infra (ADR 0011) | Any Learning term |
| 5. Rule (Learning, domain) | `app/learning/domain/learner.py` | `enrol_learner` refuses an existing Learner (`LearnerExists`), a Consent from before versions with no Learner yet (`AwaitingMigration`) and no Consent (`ConsentRequired`) | The clock, storage, Identity |
| 6. Storage (Learning, infra) | `app/learning/infra/repo_learner.py` | `add` behind the `LearnerRepository` port. A unique-key clash becomes `StorageConflict` | Any rule: the key is a backstop |

Step 3:

```python
def attempt() -> Learner:
    standing = self._identity.consent_standing(learner_id)
    existing = self._learners.get(learner_id)
    learner = enrol_learner(learner_id, standing, existing, default_engine, self._now())
    self._learners.add(learner)
    return learner


return settle_conflict(attempt)
```

### Why

- **The domain decides, from values.** `enrol_learner` gets the Consent standing, the Learner already
  stored (or None) and the time. It reads nothing itself, so its tests need no fakes.
- **The service only fetches and saves.** It holds no `if` about Consent or existing Learners: each
  refusal is an exception from the domain, and the route turns it into an answer.
- **A lower layer is asked through its service.** Learning never reads Identity's tables.
- **The database key is a backstop, not the rule.** A clash becomes `StorageConflict`, and
  `settle_conflict` (`app/application/storage_conflict.py`) runs `attempt` once more, so the domain
  gives the refusal.
- **The route holds no rule.** It maps refusals to statuses. New providers go in
  `app/api/dependencies.py`, never in the route file.

### Two requests at once

Both requests pass the domain check, because neither sees a Learner yet. Both call `add`. The first
insert wins and its caller gets 201 with the new Learner. The second clashes on the key and gets
`StorageConflict`. `settle_conflict` reruns `attempt`, which now loads the stored Learner, so
`enrol_learner` raises `LearnerExists` with it. The second caller gets 409 `already_exists` with the
first caller's Learner: the same answer as a repeat sent later.

### Tests, one kind per file

| What | File |
|---|---|
| The rule, with no fakes | `tests/test_learner.py`, `tests/test_onboarding_rules.py` |
| The repository, same suite for each adapter | `tests/test_learner_repository.py` |
| The service, over in-memory repositories | `tests/test_onboarding_service.py` (fakes in `tests/onboarding_fakes.py`) |
| Two requests at once, on a file database | `tests/test_onboarding_concurrency.py` |
| The refusals over HTTP | `tests/test_onboarding_api.py` |
