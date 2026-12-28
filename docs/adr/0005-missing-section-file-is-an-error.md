# A missing section file is an error, not a blank

When a prompt uses `{{course}}`, `{{user}}` or `{{progress}}` and the learner's file for that tag doesn't exist, rendering fails (HTTP 400, or a `done` event with an error) instead of substituting an empty string. A blank would let a misconfigured prompt run silently with a Tutor that knows nothing about the learner, which is worse than a visible failure.

## Consequences

- Any prompt that adds a tag must guarantee the file exists for every learner state, including the first session. Setup completion seeds all three files for this reason.
- Files that are the same for every learner never live in `sections/`. They belong in `prompts/`, because `sections/` exists only on the runtime volume.
