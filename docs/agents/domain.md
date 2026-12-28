# Domain Docs

Layout: **single-context**. All domain docs live under `docs/`.

How the engineering skills should consume this repo's domain documentation when exploring the codebase.

## Before exploring, read these

- **`docs/GLOSSARY.md`**: the domain glossary (single-context repo).
- **`docs/adr/`**: one file per new decision, numbered `0001-…`.
- **`docs/model-decisions.md`**: which model each prompt uses and the comparisons behind it (the living log under ADR 0004).

If any of these files don't exist, **proceed silently**. Don't flag their absence; don't suggest creating them upfront. The `/domain-modeling` skill (reached via `/grill-with-docs` and `/improve-codebase-architecture`) creates them lazily when terms or decisions actually get resolved.

Propose a new glossary term or ADR to the user, with its text, and write it only once they agree: both are Tier 1 ("Who reviews what" in `CLAUDE.md`).

## File structure

```
docs/
├── GLOSSARY.md
├── adr/
│   └── 0001-<decision>.md
└── model-decisions.md          ← model-choice log
```

## Use the glossary's vocabulary

When your output names a domain concept (in an issue title, a refactor proposal, a hypothesis, a test name), use the term as defined in `docs/GLOSSARY.md`. Don't drift to synonyms the glossary explicitly avoids.

If the concept you need isn't in the glossary yet, that's a signal: either you're inventing language the project doesn't use (reconsider) or there's a real gap (note it for `/domain-modeling`).

## Flag ADR conflicts

If your output contradicts an existing ADR, surface it explicitly rather than silently overriding:

> _Contradicts ADR-0007 (event-sourced orders), but worth reopening because…_
