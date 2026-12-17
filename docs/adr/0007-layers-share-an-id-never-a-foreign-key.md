# Layers share an id, never a foreign key

Chat and Identity (together "Layer 1" when this was written) know a User by an opaque id. Learning ("Layer 2") knows a Learner: the same person, with the same id. Learning keeps its own tables (Learners, Courses, the link between them) in the same database as the lower layers', and owns the code that reads and writes them. Inside a layer, tables use foreign keys as usual. Across layers they share the id and nothing else: no Learning table holds a foreign key to a Chat or Identity table, and the lower layers never learn that Learning exists.

We chose this so Chat stays usable as a chat engine on its own, and so a later layer (School) can live in a separate database without untangling constraints. It follows the domain-driven rule of referring to another aggregate, or another context, by identity only.

Amended by [ADR 0011](0011-four-layers-each-with-its-own-rings.md): the stack is now four named layers, Chat, Identity, Learning and School. The rule above stays; where the glue between layers lives changed (below).

## Consequences

- The database can't stop a Learner from pointing at a User that doesn't exist. The code that creates a Learner checks it (today, through the consent gate in front of Learner creation).
- Glue between the layers lives above both (in the API layer, or in the frontend's BFF) only when the layer being gated is the lower one, as Chat is for the consent check before a conversation is created. Otherwise the higher layer calls the lower one directly, through the lower layer's application ring: Learning asks Identity whether a User has consented.
