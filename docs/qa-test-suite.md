# QA Test Suite — Browser-Driven Learning Flow

Manual / AI-executable UI test scripts for the two flows that make up a learner's first
experience: **course setup** and **the first learning session**. Each is written as a
numbered script — one exact action per step, one exact expected result per step — so it can
be run identically by a human in a browser or by an AI agent driving Chrome
(`mcp__claude-in-chrome__*` tools). Neither requires reading application code to execute.

This complements, but doesn't replace, the other verification layers:
- `make test-backend` / `make test-frontend` — unit/integration tests, no network, no UI.
- `scripts/smoke_lesson_lifecycle.py` (`make smoke`) — scripted, API-level, asserts on
  `prompt_slug` and DB state directly. Fast, cheap-ish, no browser.
- `make e2e` (`frontend/e2e/`) — Playwright on every push, at desktop and phone size, with a fake
  LLM. Covers the structure of Test 1 below; see "What `make e2e` covers" under that test.
- **This document** — the only layer that reads the UI the way a learner would, with real Tutor
  replies. Required by CLAUDE.md's End-to-End Verification Gate before any change to a
  user-facing flow is considered done.

---

## How to run

**Prerequisites:** `make up` running, real `OPENAI_API_KEY` and `ANTHROPIC_API_KEY` values in
`.env` (the outline runs on `claude-sonnet-5-5`; these tests make real
LLM calls — expect real cost and latency; see "Known flaky signals" below before failing a run
on speed).

**Fresh learner, every run:** these tests assume a brand-new learner (no existing profile). Get
a clean UUID by either:
- opening a fresh Incognito/Private window, or
- clearing `localStorage` for `localhost:3000`, or
- (AI agent) opening a new tab via `tabs_create_mcp` and navigating there — a new tab does not
  by itself guarantee a new UUID if `localStorage` is shared across tabs in the same profile;
  clear storage first if re-running in the same browser profile.

**Never navigate directly to a bare, unprefixed path** (`/history`, `/chat`, etc.) during these
tests — only follow links/buttons inside the app, or the root `/`. A bare-path navigation is a
known bug (see `docs/roadmap.md` item 2) that side-effects a new session; it will contaminate
the run.

**Recording:** capture a screenshot (or note manually) at every step marked 📸 below — these are
the points most likely to silently regress in a way plain text extraction won't catch (layout,
button presence/state, missing icon, etc.).

---

## Test 1 — Course Setup (new learner onboarding)

**Preconditions:** fresh learner (see above), `make up` stack healthy (`GET /healthz` → `200`).

| # | Action | Expected result |
|---|---|---|
| 1.1 | Navigate to `http://localhost:3000` | The **consent screen** comes first, with **Continue** disabled until the box is ticked. Tick it and click **Continue**: you land on `/u/{uuid}/chat/{conversationId}`. No blank screen, no further click needed to start. A new "Setup — Profile & Goal" conversation is already **Active** in the History sidebar. |
| 1.2 | Observe the first assistant message (no user input yet) | The **AI has already sent the first message** — the input is never blank waiting on the learner. Message is a short warm welcome + one-line explanation of what's about to happen, ending with a single question asking for the learner's **name**. 📸 |
| 1.3 | Reply with a free-text message that includes your name, role, and a stated learning goal (e.g. *"I'm Alex, a backend engineer, I want to learn pandas for data analysis"*) → Enter | Message sends (appears as a right-aligned bubble); a typing indicator appears; assistant reply addresses you **by name** and asks exactly **one** question, about **what you do for work** (role, industry), even though you already mentioned your role. No re-asking for your name. |
| 1.4 | Reply describing your role and industry | Assistant reply acknowledges it briefly and asks **one** question: **what you'd like to learn**. It asks this even though you gave a goal in step 1.3: each of the four questions always gets its own turn. |
| 1.5 | Reply with what you'd like to learn | Assistant reply asks **one** question about your usual **session length** (e.g. "15 min / 30 min / an hour"). No outline yet. |
| 1.6 | Reply with a session length (e.g. "20-30 minutes") | While waiting: the dedicated **"Compiling your personalised course…"** indicator appears (spinner + "This can take a minute or two." + a live elapsed-seconds counter, e.g. "7s elapsed") — **not** the generic three-dot indicator. The counter must visibly increment across two checks a few seconds apart. Once content arrives: assistant proposes a **structured course outline**: a numbered list of modules (each with a bold title + one-sentence description), visibly tailored to the stated goal/industry (not generic). Ends by asking whether the outline looks right or needs changes. The Tutor must **not** mention **"Let's start"**: the button is the UI's to offer (step 1.7). **This is the one step with a longer limit**: 10 seconds is the target, 30 seconds or more is a fail. 📸 |
| 1.7 | 📸 Inspect the area above the message input | A highlighted bar reads **"Happy with this course outline?"** … "reply below to change it", with a prominent **"Let's start"** button (sparkle icon). It is visible without scrolling, including at mobile width. The header has **no** "Let's start" button. |
| 1.8 | Click **"Let's start"** | No error toast/banner. Within a few seconds, you are navigated into a **new** conversation, named after the proposed course, marked **Active** in History. The old "Setup — Profile & Goal" conversation remains in History but is **no longer Active**. |
| 1.9 | 📸 Inspect History sidebar | Exactly **2** conversations exist for this learner: the Setup conversation (inactive) and the new course conversation (active). No duplicates, no orphaned/empty conversations. |

**Pass criteria:** every step above matches; browser console has no errors (`read_console_messages`, `onlyErrors: true`); no HTTP 4xx/5xx in the network/API logs for this learner's requests except expected validation cases (none in this script); **latency requirement** — steps 1.2–1.5 (the framing Q&A) must each respond within **~3 seconds**, and **~5 seconds is already a fail**; step 1.6 (the course-outline compile) has its own limit: **10 seconds** is the target, **30 seconds or more is a fail**.

### What `make e2e` covers

`frontend/e2e/course-setup.spec.ts` runs this test in Chromium, at desktop and Pixel 7 size. The
Tutor's replies are fixed files in `e2e/replies/`, so it checks the flow, never what a model writes.

| Step | Checked by `make e2e` | Still manual or live |
|---|---|---|
| 1.1 | Consent first, Continue disabled until ticked, landing URL | |
| 1.2 | The Tutor sends the first message | Its tone and wording |
| 1.3–1.5 | One new reply per answer, four answers in all; no "Let's start" yet | Addressing you by name, one question at a time, not re-asking, response time |
| 1.6 | The compile indicator shows and its counter goes up; the outline is a numbered list | Tailoring to the learner, how it ends, real waiting time |
| 1.7 | Exactly one "Let's start", fully in view without scrolling, at both sizes | The bar's wording and look |
| 1.8 | A different conversation opens and its first message arrives | |
| 1.9 | Exactly two conversations, only the new one Active | |
| Pass criteria | No console errors, page errors or HTTP 4xx/5xx, except the 404 for the Setup conversation's summary, which never exists | Latency |

Also outside it: a real phone (the phone size is emulated, and in Chromium, not Safari), a learner
who asks a clarifying question instead of answering, changing the outline, and all of Test 2.

---

## Test 2 — First Learning Experience (course session lifecycle)

**Preconditions:** Test 1 completed and passed; you are inside the newly created course
conversation; header shows the course name and an **"End Session"** button.

| # | Action | Expected result |
|---|---|---|
| 2.1 | Observe the opening message (no input yet) | Module list is rendered with the **current module marked** (e.g. `→`) and the rest previewed below it. Opening explanation is tied to the learner's stated goal/background from Test 1 (not generic). Message ends by **confirming the previously-stated session length** and asking if that still works today. 📸 |
| 2.2 | Reply confirming the session length (e.g. "Yes, that works") | Assistant responds with the first real teaching content for Module 1 — framed around your stated background (e.g. references that you already know Python) — and ends with a check-in question or a choice between two directions. |
| 2.3 | Reply picking one of the offered directions | Assistant response matches the direction you picked (not the other one), includes concrete content (e.g. a code example relevant to your stated goal/industry), and ends with a follow-up question or a small task. |
| 2.4 | Reply continuing the exchange (answer the question / attempt the task) | Assistant response is topically coherent with the prior three turns — no repeated questions, no lost context, no generic restart. |
| 2.5 | 📸 Inspect header | **"End Session"** button is present and clickable. |
| 2.6 | Click **"End Session"** | A **"Session complete"** card renders in place: full module list with the current module **checked off** (✓) and the next module marked as up next (`→`); the current module also shows its **sub-point checklist** underneath (2-4 items, each with ✓/○, matching what was actually just discussed — this is the first session in this test, so at most the sub-points touched on this session should be ✓, not the whole module); a **"Where to pick up next time"** note that accurately summarizes the last topic actually covered (not boilerplate); **"Start next session"** and **"Close"** buttons both present. This must render within a reasonable time and never leave a bare spinner. 📸 |
| 2.7 | Click **"Close"** | Card dismisses. **No new conversation is created as a side effect** — this is a regression guard for the known `/history`-navigation bug (`docs/roadmap.md` item 2); explicitly check History count before/after this click. |
| 2.8 | 📸 Inspect History sidebar | Still exactly **2** conversations total (Setup + Course), same as end of Test 1. The course conversation is no longer marked Active. No duplicate "Course (2)"-style conversation appeared. |

**Pass criteria:** lesson content stays personalized and coherent at every turn; "End Session"
always produces a real summary (never hangs indefinitely, never errors); step 2.7 creates zero
new conversations — if it does, that's the `/history`-class bug recurring somewhere new and
should be filed, not waved off; **latency requirement** — every step in this test (2.1 through
2.6) must respond within **~3 seconds** (**~5 seconds is a fail**). Nothing in the
first-learning-experience flow gets the relaxed course-compile bands below — those are specific
to Test 1 step 1.6 only.

---

## Latency requirement

Two bands, depending on what the turn is doing:

| Turn type | Target | Fail threshold |
|---|---|---|
| Ordinary conversational turn (Test 1 steps 1.2–1.5; all of Test 2) | ≤ 3 seconds | ≥ 5 seconds |
| Course-outline compile (Test 1 step 1.6, only) | ≤ 10 seconds, still shown via the `CourseOutlineLoadingIndicator` (`docs/roadmap.md` item 3, shipped) | ≥ 30 seconds |

The course-outline compile used to be the one generation in the whole flow worth trading speed
for quality (see `docs/roadmap.md` item 1) — while it ran on `gpt-5.4-pro` a 1–2 minute wait was
acceptable *only* if the learner saw the dedicated indicator, not the bare chat typing indicator.
Since the move off that model (`docs/model-decisions.md` Test 1, which set the 10 s / 30 s limit;
Test 5 for the current `claude-sonnet-5-5`) the outline turn takes seconds, so it's now much closer
to an ordinary turn's budget. The indicator still fires (it's driven by prompt slug, not a timer),
but 30 seconds or more is a regression to file. Every other step failing its threshold is a
bug to file, not noise to shrug off — 3 seconds is already a noticeably long wait for a short
conversational reply, and 5+ seconds is a clear regression regardless of model.

**Both thresholds are shipped and enforced as of 2026-08-04** (`docs/roadmap.md` items 1 and 3):
`user-profile-collection` covers only the 4 framing questions on `gpt-4.1` (steps 1.2–1.5 respond
in 1.4–3.5s), and a separate `course-outline-proposal` prompt (`claude-sonnet-5-5`, set in its frontmatter)
handles just the outline turn, paired with the loading indicator above. A failing run on steps
1.2–1.5 now signals a real regression, not an open roadmap item.

---

## Other known flaky signals

- **Viewport-dependent click coordinates (AI-agent-specific):** if driving via Chrome tools,
  re-screenshot before every click rather than reusing coordinates from an earlier screenshot —
  the page viewport has been observed to resize between tool calls, which silently misdirects a
  click typed against stale coordinates. Prefer `find` (element ref) over raw coordinates where
  the tool supports it.
- **Intermittent click/focus failures on the message input (AI-agent-specific):** both raw
  coordinate clicks and `find`-based ref clicks have been observed to silently fail to focus the
  textarea on a freshly-navigated page (no error — the click "succeeds" but nothing types), with
  no clear trigger. The reliable workaround: drive the input directly via JS — set `.value`
  through the native `HTMLTextAreaElement` setter, dispatch an `input` event, `.focus()`, then
  dispatch a `keydown` `Enter` event — all in one `javascript_exec` call, avoiding any race
  between separate tool round-trips:
  ```js
  function sendMessage(text) {
    const ta = document.querySelector('textarea');
    const setter = Object.getOwnPropertyDescriptor(window.HTMLTextAreaElement.prototype, 'value').set;
    setter.call(ta, text);
    ta.dispatchEvent(new Event('input', { bubbles: true }));
    ta.focus();
    ta.dispatchEvent(new KeyboardEvent('keydown', { key: 'Enter', code: 'Enter', bubbles: true, cancelable: true }));
  }
  ```
- **Cold dev server (AI-agent-specific):** under `make up` the Next.js dev server compiles each
  route on first hit (`/` took ~17s, the chat route ~20s). During that window a Chrome-tool
  navigation can silently land back on `chrome://newtab`, and the next step fails with
  "JavaScript execution is not allowed on chrome:// pages". Warm the routes first
  (`curl -s -m 90 localhost:3000/ >/dev/null`), and if a navigation still bounces, re-run it on
  its own before batching further steps.
- **Tool round-trip latency is not negligible:** each Chrome-tool call in an AI-driven run can take
  real minutes, not seconds — don't trust an explicit `wait` duration as the true elapsed time
  since a message was sent. When timing matters (e.g. confirming a loading state is live), read
  `console` history or re-check backend logs rather than relying on wall-clock assumptions from
  your own `wait` calls.

---

## Change log

| Date | Change |
|---|---|
| 2026-08-03 | Initial version, derived from the first live run of both tests. |
| 2026-08-04 | Setup phase split (roadmap item 1) and course-outline loading indicator (roadmap item 3) shipped and live-verified; latency requirement is now enforced rather than aspirational. Added AI-agent click-reliability and tool-latency notes. |
| 2026-09-29 | Within-module progress checklist shipped (`product/use-cases/courses/session-start.md` + `session-end.md` in the vault) — step 2.6 now also checks the current module's sub-point checklist renders on the session-complete card. |
| 2026-12-18 | `make e2e` covers the structure of Test 1 on every push. Step 1.1 now starts at the consent screen, and step 1.6 no longer expects the Tutor to point at "Let's start" (its prompt forbids that). Steps 1.3–1.5 now follow the Setup prompt's four questions, and the outline limit is 10 s target, 30 s fail throughout. |
