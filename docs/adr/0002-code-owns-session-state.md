# Code owns a session's deterministic state; prompts judge only what code can't

A session's Phase (Intro, Core, Closure) is chosen by code, never inferred by the Tutor. Code knows whether this is the opening turn (empty history) and whether time is over (elapsed vs. Session Length). Only "has the Module Objective been met?" needs judgment. That question goes to a separate single-purpose guard prompt on a cheap model, which answers yes or no and does nothing else. Each Phase has its own prompt, with no state-transition language in it.

We moved here after one prompt doing both teaching and state inference produced bugs like "intro twice" and "skipped to the next session", which were invisible and untestable. The same rule applies to Setup: code counts the Framing answers to decide when the Outline Proposal starts.

## Consequences

- Most flow behaviour is plain pytest with no LLM (which Phase fires next, given the state). Prompt behaviour is tested only by the live smoke run (`make smoke`), asserting on shape, not text.
- A new "state" in a session must first be checked against this rule: if code can know it, code owns it.
