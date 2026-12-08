# No LLM framework: direct provider calls behind ports

We call the OpenAI and Anthropic APIs directly through our own `LLMPort` adapters rather than adopting LangChain, LlamaIndex or Langflow. The flows are small state machines (`if`/`elif`) with single-purpose prompts, and hexagonal ports already give the boundaries a framework would. Frameworks leak their abstractions as soon as our needs diverge from their assumptions.

## Revisit when

Any of these becomes real: retrieval (RAG) over course material, pipelines of four or more chained LLM calls with branching, or memory across sessions beyond what Progress and the section files handle. Langflow, if ever used, is a design sketchpad, not production infrastructure. Eval tooling (e.g. Promptfoo) is a test-time concern and never a runtime dependency.

The Agent Tutor does run an agent loop: chained calls with branching. That complexity lives inside the vendor's own harness, the Claude Agent SDK, behind one of our ports, not in a framework over our flows. See [ADR 0009](0009-agent-tutor-runs-on-the-claude-agent-sdk.md).
