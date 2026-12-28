# Review checklist

Read this when you review a pull request in this repo. It is how a Tier 2 review is done (CLAUDE.md,
"Who reviews what"). Use the terms in [GLOSSARY.md](../GLOSSARY.md), and read the ADRs in
[docs/adr/](../adr/) that the diff touches.

## Every PR

1. **Where each rule lives.** List every business rule the diff adds or changes, and the domain object
   or domain function that holds it (ADR 0011: rules go in a `domain` ring). A rule found anywhere
   else is a finding:
   - in a route (`app/api/`): an `if` that decides what is allowed, rather than mapping a refusal to
     a status;
   - in a repository query: a `WHERE`, join or constraint that decides something, rather than
     backing up a rule the domain already holds;
   - in the frontend: see below.

   A rule with two homes is **must fix**: the same rule, or a value derived from the same facts,
   computed in two places (domain and application, backend and frontend). The two can disagree. When
   the diff adds a domain type that holds the facts an existing function derives a rule from, the rule
   moves into that type: leaving it outside is **must fix**, even if the diff doesn't touch that
   function.

   The shapes to compare against are in [reference-use-case.md](../reference-use-case.md).
2. **Two requests at once.** For each write, say what each caller gets back when two arrive
   together: the status and the body, for the winner and for the loser. "No duplicate is created"
   is half the answer. Compare the loser's answer with what the same request gets when sent later:
   they should match.
3. **Safety and race tests fail when they should.** For each test that guards a rule or a race,
   break the code it covers in a scratch copy and run the tests there. Follow
   [planted-gate.md](planted-gate.md), "A fault in a scratch copy". A fault proves a test only when
   that test is itself among the red ones; other tests going red prove other tests. For each fault,
   report the tests that went red, and name each targeted test that stayed green: that is a finding.
4. **"Found clean" needs proof.** Report a part as clean only if you tested or traced it, and say
   how: the command and its output, or the call path from the route to the database.
5. **One port, one place that picks the engine.** When the glossary says every Tutor Engine (or every
   item of another family) exposes a concept the diff touches, find the one port that names that
   concept and the one place that picks the engine. A missing port, a branch on the engine anywhere
   else, or a caller that skips that place and reads one engine's data directly is **must fix**.

## PRs that touch `frontend/`

Does the PR put a business rule in React that the backend doesn't enforce? Say which rule, and
which backend call would accept what the UI refuses. A rule in the UI on top of the same rule in the
backend is fine. A rule only in the UI is a finding.

Does React work out, from other fields, a value the backend decides or could send (a status, a flag)?
That is a rule with two homes, not a rule on top of the backend's: **must fix**, unless the PR says
why.

## What you report

One list of findings, each with a `file:line`, what is wrong and how it fails. Mark each one
**must fix** or not: a must-fix finding is fixed before the merge, or the user decides (Tier 2 in
CLAUDE.md). Then the parts you found clean, each with its proof from step 4.
