# learn-with-claude: the teaching files, and how they could ship with the Agent Tutor

Research for issue #32 (map #30). This file records facts, not a recommendation. Vocabulary follows
`docs/GLOSSARY.md` on `factory-setup`. That file isn't on `main` yet, and this branch starts from `main`.

## Sources and which version counts

- **Canonical source:** `github.com/elmika/learn-with-claude`, branch `main`, head `6b13892`
  ("Cleanup test states."). I fetched it through the GitHub API on 2026-12-07. The repo is public and
  not a fork. It belongs to `elmika`, GitHub reports its licence as `MIT`, and it was last pushed on
  2026-04-13.
- **Local clones:** there are two, `learn-ai-again/` and `learn-ai-for-eng-senior/`, under the
  read-only folder `learn-with-claude/`. Both track the same `origin`. Each has `first-test` checked
  out (`854b028` "Lesson 6"), which carries personal learner data and lacks `LICENSE` and
  `.gitignore`. The `learn-ai-for-eng-senior` clone also has an **uncommitted** edit to
  `.claude/commands/session-close.md` (see below). Unless a section says otherwise, everything here
  describes `main`. The local variants come up only where they show how the files behave in real use.
- Paths below are relative to the learn-with-claude repo root unless prefixed with this repo's paths.

## 1. Inventory

The tracked files on `main` (13 in all):

| File | Role |
|---|---|
| `CLAUDE.md` | The whole tutor persona and method. Covers startup checks, onboarding questions, building the course outline, session rhythm, teaching method, the notes, progress and profile formats, and tone. Claude Code loads it automatically as project memory. |
| `.claude/commands/start.md` | The `/start` slash command. It reads the learner files, writes the opening greeting and course map, starts the session clock and asks one retrieval question. It sends a new learner to onboarding. |
| `.claude/commands/session-close.md` | The `/session-close` slash command, a 3–5 min wrap-up: recap, a synthesis question, Socratic capture saved as notes, a silent progress update and a closing line. |
| `.claude/commands/review.md` | The `/review` slash command. It shows the learner's saved notes for the current course verbatim. |
| `courses/_template.md` | Template for a course file: title, target learner, goal, suggested session length, then Modules (Outcome, Key concepts, Teaching notes) and Adaptation notes. |
| `courses/examples/business-fundamentals.md` | Sample course (7 modules, 20 min sessions, for secondary-school students). `CLAUDE.md:39` uses it as a base when the topic matches. |
| `courses/examples/docker-reactivation.md` | Sample course (7 modules, 30–45 min sessions, for someone returning to Docker). |
| `learner/.gitkeep`, `learner/notes/.gitkeep`, `learner/progress/.gitkeep` | Empty placeholders that create the runtime learner folders. |
| `README.md` | Human docs: how to start (open the folder in Claude Code, type `/start`), a trust-prompt explanation and the MIT notice. It isn't instructions to the tutor. |
| `LICENSE` | MIT, "Copyright (c) 2026 Mikael Baron". |
| `.gitignore` | Ignores `.DS_Store` and `.claude/settings.local.json`. It does **not** ignore `learner/`. |

There are no skills, hooks, agents, `settings.json`, scripts or MCP config on `main`. `README.md:29`
says the same: behaviour is "defined entirely in four markdown files" (`CLAUDE.md` plus the three
commands).

Files that are off `main` and only local:

- `learn.sh` (on `first-test`): `cd "$(dirname "$0")"; claude "/start"`. It launches the CLI with `/start` already typed.
- `.claude/settings.local.json` (gitignored): one permission, `Bash(ls <absolute local path>/courses/examples/business-fundamentals*)`.
- `learner/profile.md`, `learner/progress/*.md`, `learner/notes/**`, `learner/exports/*.md`: real learner state, which shows how the files work in practice. The format observations below come from these files. Their content isn't reproduced here.

## 2. What assumes a terminal or Claude Code CLI features

| Assumption | Where |
|---|---|
| The learner **types slash commands** (`/start`, `/session-close`, `/review`). | `README.md:5,21-24`, `CLAUDE.md:48-54,65,82` |
| The tutor **runs `/session-close` itself** when the clock fires, so one command invokes another. | `CLAUDE.md:54,65`, `start.md:52` |
| **Bash tool**: `date +%s` captures the session start, and later checks compare "now" to the wrap-up trigger. No timer pushes the check: the model has to remember to look. | `start.md:46-54`, `session-close.md:5` |
| **`CLAUDE.md` auto-loaded** as project memory ("On every startup"). | `CLAUDE.md:9-14` |
| **Local filesystem tools** (read, write, list folders) on paths relative to the working directory: `learner/profile.md`, "all files in `learner/progress/`", `learner/notes/`, `courses/examples/`. | `CLAUDE.md:11-14,39,42,72,88`, `start.md:5-13`, `session-close.md:39,44`, `review.md:1-3` |
| **One learner per folder.** Paths carry no learner id, and the folder is the learner. | all of the above |
| **Claude Code trust prompt** and a terminal for `find . -type f`. These are human-facing. | `README.md:26-32` |
| **Claude Code subscription** as the only requirement. | `README.md:11-14,80` |
| `claude` CLI launcher. | `learn.sh` (local only) |
| Absolute local path in a Bash permission. | `.claude/settings.local.json` (local only, gitignored) |
| Course content assumes the learner has a terminal (`docker run`, "what is a terminal?"). This is teaching content, not harness. | `courses/examples/docker-reactivation.md:18,50` |

No file tells the tutor to use **git**. `README.md:62` only tells the human they can "version it".

`/review` shares its name with a built-in Claude Code command (PR review). I didn't confirm which one
wins, in the CLI or in the Agent SDK.

## 3. What it reads and writes about the learner, compared with our formats

### learn-with-claude's files

| File | Written by | Read by | Format |
|---|---|---|---|
| `learner/profile.md` | onboarding (`CLAUDE.md:31`) | startup, `/start`, `/review` | Template at `CLAUDE.md:111-125`: `# Learner Profile`, then bold fields **Name**, **Learning style**, **Session length**, then `## Background` (free text, "their words") and `## Active courses` (a list of `<topic> → learner/progress/<slug>.md`). Its existence is the "onboarded" signal (`CLAUDE.md:11-13`, `start.md:5-7`). |
| `learner/progress/<topic-slug>.md` | course-outline step (`CLAUDE.md:42`), then `/session-close` step 4 every session | startup, `/start` | Template at `CLAUDE.md:86-107`: `# Progress: <Topic>`, then `## Status` ("Module X of Y — name"), `## Completed` (`- Module N: name ✓`), `## Current` (module and where we stopped), `## Next` (upcoming modules), `## Notes` (how this learner engages). One file per course, so several courses are possible. |
| Course outline | `CLAUDE.md:42` saves the confirmed outline **into the progress file**. When a match exists, `courses/examples/<x>.md` (the `_template.md` format) is used as a base. | `/start` | There is no separate per-learner outline file. `start.md:13` reads "the course outline referenced in the active progress file (from `courses/examples/`)", but the progress template has no field for that reference. In the local learner files, the module list lives only in the progress file's Completed, Current and Next lists. |
| `learner/notes/YYYY-MM-DD-<topic-slug>.md` | `/session-close` step 3 (`session-close.md:33-40`) | startup (`CLAUDE.md:14`), `/start`, `/review` | `CLAUDE.md:76-80`: `# Notes: <Topic> — YYYY-MM-DD`, then the learner's own words **verbatim**. |
| `learner/exports/YYYY-MM-DD-NN-<slug>.md` | only in the **uncommitted local** `session-close.md` (a new step 5) | nothing | A verbatim transcript with speaker labels and no tool calls, under the header `# Transcript: <Topic> — <Module or "Setup"> — YYYY-MM-DD`. It isn't on `main`. |

The local learner files drift from the templates in three ways:

- The profile has an extra `## Completed courses` section.
- Notes sit in per-course subfolders (`learner/notes/<course-slug>/...`) rather than the flat name in `session-close.md:39`.
- A free-form `pending-questions.md` sits among the notes.

The model doesn't hold to the paths and sections exactly.

### Our files (this repo)

| Our file | Path | Format source |
|---|---|---|
| Learner Profile | `sections/user/<user_id>.md` | `prompts/user-profile-extraction.md`: H2 sections `Name`, `Work`, `Technical background`, `Goal`, `Session length` (number and unit, or `Not specified`), and an optional `Other context`. The Setup extraction writes it. Under the same contract it's written last, as the `has_profile` signal (`app/learning/setup_completion.py`). |
| Course Outline | `sections/course/<user_id>.md` | `prompts/course-outline-extraction.md`: `# {Course Title}`, a one-sentence goal, then `## Modules` as a numbered list of `**{Module name}** — {one line}`. |
| Progress | `sections/progress/<user_id>.md` | `prompts/progress-wrap-up.md`: five H2 sections, `What the student knows`, `Patterns to reinforce (common mistakes)`, `Side quests: Dynamic topics` (Completed/Available), `Progress - Current state` (must say "Next, we'll continue/move on to Module N"), and `Module checklist` (`Module <N>` plus `- [x]`/`- [ ]` lines). The seed in `app/learning/setup_completion.py` (`_INITIAL_PROGRESS`) has only the first four. `app/learning/session_summary.py` parses the module number and checklist. |

### Where the two differ

- **Paths and identity:** learn-with-claude uses one folder per learner with fixed relative names. We
  use one file per tag, keyed by `user_id`.
- **Profile fields:** they keep `Learning style` as a field. We have no such field, and it could only
  go under `Other context`. They fold work, background and goal into free-text `Background`, where we
  split them into `Work`, `Technical background` and `Goal`. They have `Active courses`, which we
  don't have (one Course per learner). Both have Name and Session length, but our Session length is
  normalised to a number and unit, and theirs is "15 min / 30 min / 1 hour+".
- **Outline:** they have no standalone outline document, so the module list sits inside progress.
  Ours is a separate Course Outline (title, goal, numbered Modules). Their sample courses have richer
  modules (Outcome, Key concepts, Teaching notes, Adaptation notes) that have no slot in our Course
  Outline.
- **Progress:** the two section sets don't overlap. They track a whole-course status (Completed,
  Current, Next) with ✓. We track knowledge, mistakes, Side Quests, a "Next, we'll … Module N"
  sentence and a checklist for the Current Module. Their `## Notes` (engagement) loosely matches our
  `Patterns to reinforce`. Nothing in ours matches their Completed and Next lists, and nothing in
  theirs matches our `What the student knows`, Side quests or Module checklist.
- **Notes (verbatim learner words):** we have no equivalent learner file. That's the open "Agent
  Tutor's own working files" item in map #30.
- **Writers:** their tutor writes all files freely during the conversation. Ours come from
  extraction or synthesis calls owned by code (Setup completion, Wrap-up), with atomic writes.

## 4. Onboarding, sessions and end of course

- **Onboarding (their equivalent of our Setup):** the trigger is that `learner/profile.md` is missing
  (`CLAUDE.md:11-12`, `start.md:7`). The tutor gives a one-sentence welcome, then asks five questions
  one at a time: name, topic, level, learning style, session length (`CLAUDE.md:22-28`). It saves the
  profile and asks "does this look right?" (`CLAUDE.md:30-33`). Then it builds the outline: it
  matches `courses/examples/` or builds 5–8 modules from scratch, each with a one-line outcome. It
  shows the outline, revises it until the learner confirms, saves it to `learner/progress/<slug>.md`,
  and starts Module 1 straight away in the same conversation (`CLAUDE.md:37-42`). Onboarding and the
  first teaching session aren't separated. Our Framing asks for goal, background and session length,
  not learning style or level as separate questions.
- **Session open (`/start`):** the tutor reads the profile, all progress files, all notes and the
  referenced course file (`start.md:9-13`). It writes a 4–6 line greeting in prose that names one
  concrete moment from last time, and says less if the notes don't give it one (`start.md:19-27,94`).
  It then shows a course map with ✓ for done modules and → for the current one (`start.md:29-42`),
  and waits. It starts the clock with `date +%s` and sets the wrap-up trigger to session length minus
  5 min (`start.md:46-54`). It asks one retrieval question on the previous module, skipped in the
  first session (`start.md:56-67`).
- **Teaching:** one concept at a time, with a check question after each, adapted to the profile
  (`CLAUDE.md:58-65`). There's no Module Objective check. The nearest rule is "Don't move on until
  it lands", which applies per concept.
- **Session close (`/session-close`):** it fires when the clock trigger passes, at a natural
  stopping point near the cutoff, or when the learner signals they want to stop
  (`session-close.md:3-9`). In order, it gives a recap of 2–3 bullets, asks one synthesis question,
  runs the Socratic capture and saves the answer verbatim to notes, updates progress silently, and
  ends with one closing line (`session-close.md:13-56`). Total budget is 3–5 min, and the capture and
  progress update are never skipped (`session-close.md:60-65`). Unlike our Closure, this is a cutoff
  the model enforces: "do not stretch" (`CLAUDE.md:65`). There's no End Session control. The learner
  just says so, or types `/session-close`.
- **End of course: not defined.** No file on `main` says what happens after the last module. There's
  no completion state in the progress template, no certificate or summary step, and no move of the
  course out of `Active courses`. The `## Completed courses` section in a local profile shows the
  model improvising. This is a gap for #39.

## 5. Shipping options and licence

Facts that bear on the options:

- **Licence:** MIT (`LICENSE`, and GitHub's `license.spdx_id`). The only condition is that the
  copyright notice and permission notice are "included in all copies or substantial portions". The
  copyright holder is Mikael Baron, and the repo owner is `elmika`, the same owner as
  `elmika/conversation-engine`. I found no other ownership constraint, CLA or third-party content.
  I didn't check where the sample courses came from.
- **Size and shape:** the behaviour is 4 markdown files plus 3 course files (`_template.md` and 2
  examples). Everything is plain markdown with no code (`README.md:28`).
- **Mutable state lives inside the repo tree.** The teaching files write to `learner/` under the repo
  root, and `.gitignore` doesn't exclude it. So a checkout used as a working folder gets dirty
  straight away, as both local clones show. Every shipping option has to separate the read-only
  teaching files from a per-learner `learner/` folder (see #35).
- **Upstream activity:** the last push to `main` was on 2026-04-13. Real-use changes since then
  (transcript export, notes subfolders) are local and unpushed. Shipping from `main` wouldn't include
  them.
- **Doc-reference check:** `factory-setup` has a doc-reference check ("public files never point at
  gitignored docs"). I didn't confirm whether vendored files that name `learner/...` paths, which
  don't exist in this repo, would trip it.

The options, with what each implies (general mechanics, not tested here):

| Option | What it means here |
|---|---|
| **Vendored copy** | Copy the 4 behaviour files and `courses/` into this repo at a recorded upstream commit (for example `6b13892`), and keep `LICENSE` beside them. The copy shows up in diffs and PR review, and works with Docker-only builds and offline CI. Upstream changes need a manual re-sync. Local edits, such as replacing slash commands or `date +%s`, become a fork of the teaching. |
| **Git submodule** | Pin `elmika/learn-with-claude` at a commit. CI checkout and the Docker build context need submodules initialised. The submodule's tree includes `learner/` placeholders and isn't designed to be read-only at runtime, so it would serve as a read-only source, copied or mounted per learner. Any adaptation means changing upstream or patching at build time. |
| **Fetch at build time** | The repo is public, so no auth is needed. A `git clone --depth 1` or the GitHub tarball at a pinned SHA in the Dockerfile works, but `docker build` then needs network, and the build is only reproducible if the SHA is pinned. Same adaptation constraints as the submodule. |

## Conflicts and links to flag (not resolved here)

- **ADR 0002 (code owns session state):** learn-with-claude makes the model own the session clock
  (Bash `date`), the wrap-up trigger and the progress writes. That conflicts with the ADR if run as
  written. It's relevant to #34.
- **ADR 0003 (no LLM framework):** an agent harness (Claude Agent SDK or Managed Agents) may count as
  the kind of framework this ADR rejects. Its "Revisit when" clause mentions memory across sessions.
  This needs an explicit decision in the spec.
- **ADR 0005 (missing section file is an error):** learn-with-claude treats a missing profile as
  "start onboarding", not as an error. That matches our `has_profile` signal, but the Agent Tutor
  must still guarantee that all three of our files exist after its Setup.
- `prompts/progress-wrap-up.md` defines five Progress sections, but the seed in
  `app/learning/setup_completion.py` writes four, and its comment says "four-section structure". This
  is an existing inconsistency in this repo, noticed in passing.

## Not confirmed

- How the Claude Agent SDK or Managed Agents load `CLAUDE.md` and `.claude/commands/*.md`, for
  example whether the project setting sources must be enabled, and whether a slash command can be
  invoked programmatically. I didn't check vendor docs here. That's for #31.
- Whether `/review` collides with Claude Code's built-in `/review`.
- What `start.md:13` means by "the course outline referenced in the active progress file", given the
  progress template has no reference field.
- Whether the doc-reference check on `factory-setup` would object to vendored files.
- Where the sample course content came from (assumed to be the author's own).
