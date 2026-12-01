---
name: model-evaluation
description: "Check API keys, find new models, and run live head-to-head model comparisons (compare_outline_models.py, compare_session_models.py, ResultsLog, evals/results). Use before switching a prompt's pinned model or running any live script against the stack."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

**Check API keys first:** `make check-keys` (`scripts/check_api_keys.py`) verifies the
`OPENAI_API_KEY`/`ANTHROPIC_API_KEY` in `.env` against each provider's free `/v1/models`
endpoint and flags a running `api` container still holding an old key (`.env` edits need
`docker compose up -d api`). Run it before any live script below — the app reports a rejected
key only as a generic "502 Upstream … API error".

**Check for new models:** `make check-models` (`scripts/check_new_models.py`) diffs both
providers' live model lists against `model_registry.py`/`pricing.py` and reports NEW (released
in the last 180 days, not registered), UNPRICED and GONE (registered but retired) models. Neither
API exposes prices, so it prints the pricing pages to look them up by hand. Run it before any
model comparison — newer models keep shipping between tests.

**Compare candidate models:**
```bash
python3 scripts/compare_outline_models.py                                              # all profiles, default models
python3 scripts/compare_outline_models.py --models gpt-5.4-pro,gpt-5.6-luna --profiles nurse-research-statistics
```
Live head-to-head tool (needs `make up` + a real `OPENAI_API_KEY`, real cost) for deciding whether
to switch a prompt's pinned model. Drives the real flow against the running stack, varying only
`model_slug` on the turn under test, so the comparison sees exactly what a learner would — not a
re-implementation of the prompt/template logic. Used for the `gpt-5.6-luna` vs. `gpt-5.4-pro`
evaluation (`docs/architecture-decisions.md` §5); currently scoped to the setup/outline turn only.
Expected to be extended to other flow stages (lesson core/closure) and, once a second `LLMPort`
adapter exists, other providers — this will become routine as models keep shipping.

Every run is **recorded, not cached**: appended to `evals/results/<script>.jsonl` (committed —
these are the evidence behind `docs/model-decisions.md`, shareable as-is; see `evals/README.md`)
by `scripts/model_compare_results.py`. A (profile, model) cell already recorded under the same
prompt bodies and context models is shown from the log instead of re-run, so adding a model
only pays for the new cells. The key deliberately excludes the target prompt's own `model:` line
(the candidate overrides it) but includes the pinned models of the scenario's *other* prompts
(those turns run on their pins) — so switching a prompt's model doesn't throw away its own
comparison, while switching an upstream prompt correctly forces fresh runs. `--refresh` re-runs
and appends a newer record (never overwrites — e.g. to check a model hasn't drifted);
`--no-record` runs live without recording; `--label "Test N"` tags records to match the test
write-up. Any future per-tier comparison script (structured-extraction, guard tiers — see
`docs/model-decisions.md` "Claude as a second provider") should reuse `ResultsLog` rather than
re-inventing this.

```bash
python3 scripts/compare_session_models.py --target course-session-init --models claude-haiku-4-5,claude-sonnet-5-5
python3 scripts/compare_session_models.py --target course-session-core --models claude-sonnet-5-5
```
Chat-latency-tier counterpart, for `course-session-init/core/closure` and `user-profile-collection`
— the highest-traffic prompts (every session runs through them, not a one-time setup turn). These
four don't share one comparison shape, so `--target` picks a purpose-built scenario per prompt
(single opening turn, N canned mid-lesson turns, a forced time-over transition, etc. — see the
script's own docstring). Only the turn(s) matching `--target` get an explicit `model_slug`
override; every other turn in the scenario stays on its own currently-pinned model, so e.g.
comparing `course-session-core` doesn't also vary the objective-complete guard and confound the
result. Shares `scripts/session_test_utils.py` (admin-route SSE driving, throwaway section-file
provisioning, the `age_conversation`/`set_objective_met_db` DB shortcuts used to force phase
transitions deterministically — same technique as `make smoke`; `turn_models` reads which model
actually served each turn from the `runs` table, since SSE doesn't expose it) and the same
`ResultsLog`, in its own `evals/results/session_compare.jsonl`.
