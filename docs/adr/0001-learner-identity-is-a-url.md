# Learner identity is an unguessable URL; admin is a static token

A learner has no login. The browser generates a random id on the first visit, and the learner's home is `/u/{id}/…`. That URL *is* the account: if it's lost, so are the Course and Progress. The UI must therefore tell the learner to bookmark it once the Course Outline exists. We chose this so that a demo audience meets no signup wall.

The Admin is gated differently: a static bearer token from an env var, checked by one FastAPI dependency (`secrets.compare_digest`). Every endpoint that reads across learners lives under `/admin/*`, never as an authenticated variant of a `/u/{id}/…` route. Keeping the learner router open and the admin router closed means no hidden auth branch inside an otherwise open router.

## Consequences

- Neither mechanism caps spend if the learner URL scheme is scraped or looped by a script. Usage ceilings are a separate, open problem.
- A second admin role (one per tenant) is one more token mapped to a role string in the same dependency. The URLs don't change.

Extended by [ADR 0008](0008-client-created-ids-and-idempotent-creation.md): every entity, not only the learner, gets a client-generated id.
