---
name: learning-section-files
description: "Rules for learner section files (sections/<tag>/<user_id>.md), {{course}}/{{user}}/{{progress}} prompt tags, and the prompt seeding system. Use when adding a section tag to a prompt, writing to sections/, showing data for a past session, or editing prompts/*.md."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

**Prompt system:** Prompts are stored in SQLite, seeded from `prompts/*.md` on every startup (upsert — edits via admin UI are overwritten on restart if a matching file exists). See `docs/prompts.md` for full architecture, current DB state, and safe editing workflow.

**Section-file invariant:** Prompts may embed `{{course}}`, `{{user}}`, `{{progress}}` tags, which the resolver expands from `sections/<tag>/<user_id>.md`. A **missing** section file raises (surfaced as HTTP 400 / a `done` error event) — this strictness is deliberate, to catch misconfigured prompts. Therefore: any prompt that adds a section tag must guarantee that file exists for **all** learner states, especially the first session (a new learner has no `progress` file until a session ends). Setup completion seeds all three files for exactly this reason — see `app/learning/application/setup_completion.py`.

`sections/` itself is gitignored and only ever exists on the persistent volume, populated at runtime — never put a static, shared prompt template there. A file that's the same for every learner (a system prompt, even one used only for a background/end-of-session action) belongs in `prompts/`, seeded into the DB like every other prompt. Learned the hard way (2026-09-18): `sections/progress/progress-wrap-up.md` held the wrap-up instructions for post-session progress synthesis, but a fresh Fly volume never had it — `synthesise_progress()`'s best-effort error handling silently swallowed the resulting `FileNotFoundError`, and every learner's progress stayed frozen on its seeded placeholder forever. Fixed by moving it to `prompts/progress-wrap-up.md`.

**Section files are current state, not history.** Each learner's `course`/`user`/`progress` file is overwritten by every later session and by a new setup. Anything shown for a *past* conversation must be saved with that conversation when it happens, never rebuilt from today's section files. Rebuilding made every past session show the latest outline. That was fixed on 2026-10-31 with per-conversation snapshots (`app/learning/infra/summary_snapshot.py`). Follow the same pattern for any new per-session view.
