# The Agent Tutor runs on the Claude Agent SDK, inside our backend

The Agent Tutor runs learn-with-claude's teaching files through the Claude Agent SDK, in our own backend, rather than on Claude Managed Agents. The SDK loads the teaching files as a project and runs them as written, keeps each learner's workspace as files we own, stored the same way as today's learner files, and keeps the pilot's data with us. Managed Agents gives sandboxes and a hard budget per session, but it's in beta, isn't eligible for zero data retention, doesn't document whether it loads CLAUDE.md and commands, and keeps learner state in memory stores rather than in our files.

The agent loop sits behind a port, in the same way as `LLMPort`. The port is generic (run an agent in a working directory, with a set of tools and a budget, and stream back its text and tool events), and the SDK adapter is infrastructure (Layer 1b). Layer 2 decides which teaching files run, in which workspace, and routes each Course to its Tutor Engine.

## Consequences

- Spend is estimated, as it is for the Scripted Tutor: ceilings are checked before each learner turn, and a budget per turn caps how far one turn can overshoot. Ceilings guard against runaway use; they aren't hard limits.
- Isolating learners from each other and from the host is our job: the tools the agent may use, the directory it may touch, and the container.
- Each live session is a subprocess of roughly 1 GiB RAM. The pilot caps concurrent Agent sessions (about 5), shows a friendly "busy" message past the cap, and logs an alert whenever the cap is reached.
- The SDK runs Claude models only, so the Agent Tutor's model is chosen by a recorded comparison (ADR 0004) among Claude models.
- This is the vendor's own harness, not an LLM framework over our flows: [ADR 0003](0003-no-llm-framework.md) still holds for the Scripted Tutor and every other call.

## Revisit when

Managed Agents leaves beta and documents loading CLAUDE.md and commands; or we need isolation stronger than our container gives; or the pilot outgrows what one host can run.
