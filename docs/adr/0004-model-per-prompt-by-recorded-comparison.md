# Each prompt pins its own model; a switch needs a recorded comparison

Every prompt names its model in its own frontmatter, and the two providers (OpenAI, Anthropic) are routed by the model's `provider` in the registry. So each call gets the cheapest model that does its job: a frontier model for the Outline Proposal and the session Phases, a nano-tier model for one-word guards. We don't use one model for everything.

A model switch is made only after a head-to-head on the real running flow, with the raw outputs appended to `evals/results/` and the verdict written up in `docs/model-decisions.md`, including rejected candidates. Public benchmarks proved a poor proxy for these prompts, and an unrecorded switch gets re-litigated later.

## Consequences

- `docs/model-decisions.md` is the living record of which model each prompt uses and why. It isn't an ADR, because each individual choice is cheap to reverse.
- Moving a prompt to a provider the consent screen doesn't name is a consent change. Update the consent text in the same change.
