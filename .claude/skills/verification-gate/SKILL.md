---
name: verification-gate
description: "Details of the end-to-end verification gate: smoke tests (make smoke), browser tests (make e2e), the browser QA suite, and Fly deploy pitfalls. Use when finishing a user-facing change, writing the status summary, or deploying."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

## End-to-End Verification Gate

A change to a user-facing flow is **not "done" and never "ready to merge" until the actual flow has been exercised against the running stack** (`make up` + the real path end-to-end), not just unit tests. Passing tests and a clean code review are necessary but **not sufficient** — green tests ≠ working flow.

- After finishing a feature or a review pass on a branch, smoke-test the real path (e.g. for the learning flow: new user → setup → outline → complete-setup → first course session → end-session → next session).
- For the **course-session lifecycle** (intro → core → closure, session-length capture/time-over), `make smoke` runs a scripted, self-checking live test against the running stack (`scripts/smoke_lesson_lifecycle.py`). It needs `make up` + a real `OPENAI_API_KEY` and makes real LLM calls. Use/extend it as the standing closing gate for that flow.
- `make e2e` runs course setup in a real browser (Playwright, desktop and phone size) on a throwaway stack, and CI runs it on every push. It needs no API key and doesn't touch `make up`.
  - **It proves** the production frontend, the BFF and the real API work together from consent to the first session: turn count, compile indicator, "Let's start", conversations and History, no console or HTTP errors.
  - **It doesn't prove** anything a model decides or how long it takes: the Tutor's replies are fixed files (`e2e/replies/`). Prompt or model changes, personalisation, latency, a real phone, and everything after the first session's opening message still need a live run. A green `make e2e` alone doesn't close this gate.
  - Changing the setup flow means updating `frontend/e2e/course-setup.spec.ts`, and the reply files if the turns change. A failure leaves a report and trace in `e2e-output/`.
- `docs/qa-test-suite.md` is the browser-level counterpart to `make smoke` — numbered UI scripts (exact action → exact expected result) for course setup and the first learning session, runnable identically by a human or an AI agent driving Chrome. Use it as the concrete checklist when this gate calls for exercising the actual UI, and extend it whenever a new user-facing flow needs the same treatment.
- When a change depends on cached state, exercise a path that leaves a page and comes back without reloading, because a full load empties the cache.
- In your summary, state explicitly **what was exercised and what was not** (e.g. "API + BFF verified via curl; browser UI not clicked through").
- Do not describe a branch as "ready to merge." Report status and leave the merge decision to the user.
- `fly deploy` builds from the working tree, not git — deploying an uncommitted fix leaves prod running code that git history shows nothing about. Commit before (or immediately after) deploying, so the deployed state is always reproducible from `git log`.
- Fly apps that proxy or terminate a learner-facing SSE stream (e.g. the Next.js frontend) must have matching `auto_stop_machines`/`min_machines_running` settings to any backend they call end-to-end — an asymmetric setup (one app always-on, the other scaling to zero on idle) lets a cold start race an SSE connection and silently hang it with no error surfaced, easy to mistake for an app bug. Confirmed 2026-09-24: `skillforge-web`'s `min_machines_running=0` while `learning-platform`'s was `1` caused exactly this after a learner paused to read a course outline.

## Feature List Gate

`docs/features.md` is the canonical list of user-facing features, maintained for UX review.

**Updating `docs/features.md` is MANDATORY and must be the last step of every task that touches user-facing behaviour.** This includes new UI, changed interactions, new API behaviour surfaced in the UI, and removed functionality. Do not consider a task complete until the feature list has been updated.
