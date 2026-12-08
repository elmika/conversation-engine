# Layers share an id, never a foreign key

The generic chat engine (Layer 1) knows a User. The learning platform (Layer 2) knows a Learner: the same person, with the same id. Layer 2 keeps its own tables (Learners, Courses, the link between them) in the same database as Layer 1's, and owns the code that reads and writes them. Inside a layer, tables use foreign keys as usual. Across layers they share the id and nothing else: no Layer 2 table holds a foreign key to a Layer 1 table, and Layer 1 never learns that Layer 2 exists.

We chose this so Layer 1 stays usable as a chat engine on its own, and so a later layer (schools, Layer 3) can live in a separate database without untangling constraints. It follows the domain-driven rule of referring to another aggregate, or another context, by identity only.

## Consequences

- The database can't stop a Learner from pointing at a User that doesn't exist. The code that creates a Learner checks it (today, through the consent gate in front of Learner creation).
- Glue between the layers lives above both: in the API layer, or in the frontend's BFF. Layer 2's own contracts never mention Layer 1 concepts such as Consent.
