# The client creates every entity's id; creation is idempotent

This extends [ADR 0001](0001-learner-identity-is-a-url.md), which already has the browser generate the learner's id. Every entity follows the same pattern: User, Learner, Course, Consent, and anything added later. The client generates a random UUID and sends it in the body of a `POST` to the collection. The server checks that it's a UUID and creates the entity, or answers `409` if that id is taken, with the existing entity, or null if the id is someone else's. A Learner has the same id as its User.

We chose one pattern for every entity so that retries and double taps are harmless (the same id comes back as `409`, not as a duplicate), and so a multi-step flow such as onboarding can be resumed from wherever it stopped. We considered server-generated ids with `POST` and `201`. They are equally RESTful, but they need a second id to map a Learner onto its User, and a retry creates a duplicate.

## Consequences

- An id must stay unguessable: always a UUID version 4, from `crypto.randomUUID()`, never sequential, time-ordered (v7) or derived. The server rejects any other version.
- Onboarding is four independent calls: create the User, record a Consent, create the Learner, create the Course. The BFF chains them so the browser sees one step. A User without a Consent, a Learner or a Course is a valid resting state that the next visit completes. Orphaned Users are accepted.
