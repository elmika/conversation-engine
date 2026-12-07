# How is the Agent Tutor hosted?

Research for ticket #31 (map #30). The question: should the Agent Tutor run on the **Claude Agent SDK
inside our own FastAPI backend**, or on **Claude Managed Agents**, where Anthropic hosts the agent loop
and the sandbox? This file records facts and their sources. It makes no recommendation.

Docs were read on 2026-12-07. Both products move fast, and Managed Agents is in beta (header
`managed-agents-2026-04-01`), so re-check any fact before relying on it.

Short names used below:

- **SDK**: Claude Agent SDK, Python package `claude-agent-sdk`. Docs are under `code.claude.com/docs/en/agent-sdk/`.
- **CMA**: Claude Managed Agents. Docs are under `platform.claude.com/docs/en/managed-agents/`.

Source pages:

| Key | URL |
|---|---|
| SDK-host | https://code.claude.com/docs/en/agent-sdk/hosting |
| SDK-stream | https://code.claude.com/docs/en/agent-sdk/streaming-output |
| SDK-loop | https://code.claude.com/docs/en/agent-sdk/agent-loop |
| SDK-cost | https://code.claude.com/docs/en/agent-sdk/cost-tracking |
| SDK-hooks | https://code.claude.com/docs/en/agent-sdk/hooks |
| SDK-features | https://code.claude.com/docs/en/agent-sdk/claude-code-features |
| SDK-skills | https://code.claude.com/docs/en/agent-sdk/slash-commands |
| SDK-secure | https://code.claude.com/docs/en/agent-sdk/secure-deployment |
| CC-hooks | https://code.claude.com/docs/en/hooks (`UserPromptSubmit`) |
| CMA-overview | https://platform.claude.com/docs/en/managed-agents/overview |
| CMA-sessions | https://platform.claude.com/docs/en/managed-agents/sessions |
| CMA-ops | https://platform.claude.com/docs/en/managed-agents/session-operations |
| CMA-events | https://platform.claude.com/docs/en/managed-agents/events-and-streaming |
| CMA-deltas | https://platform.claude.com/docs/en/managed-agents/event-deltas |
| CMA-env | https://platform.claude.com/docs/en/managed-agents/environments |
| CMA-sandbox | https://platform.claude.com/docs/en/managed-agents/cloud-containers (Cloud sandbox reference) |
| CMA-files | https://platform.claude.com/docs/en/managed-agents/files |
| CMA-memory | https://platform.claude.com/docs/en/managed-agents/memory |
| CMA-skills | https://platform.claude.com/docs/en/managed-agents/skills |
| CMA-budgets | https://platform.claude.com/docs/en/managed-agents/budgets |
| CMA-ref | https://platform.claude.com/docs/en/managed-agents/reference |

## 1. Streaming partial text and tool events to a web client

### SDK

- By default the SDK yields one complete `AssistantMessage` per content block (text or tool call), once that block is done. Setting `include_partial_messages=True` adds `StreamEvent` messages that wrap the raw Messages API stream events: `message_start`, `content_block_start`, `content_block_delta` (`text_delta`, `input_json_delta`), `content_block_stop`, `message_delta` and `message_stop`. [SDK-stream]
- Tool calls stream too. `content_block_start` names the tool, and `input_json_delta` carries its input as it is generated. After a tool runs, a `UserMessage` carries the result. [SDK-stream, SDK-loop]
- Stream events come only from the main session. Subagents' token-level deltas are not forwarded. [SDK-stream]
- If a stream is cut off, `message_stop` still arrives. Before Claude Code v2.1.290 (Python SDK v0.2.164) a cut stream could end the turn without it. [SDK-stream]
- The SDK runs inside our process, so it does not talk to the browser at all. Getting events from the SDK iterator to the phone over SSE or WebSocket is our code. The hosting page describes this shape: the container exposes an HTTP or WebSocket endpoint and calls the SDK internally. [SDK-host]

### CMA

- Events travel over SSE from `GET /v1/sessions/{id}/events/stream`. A stream delivers only events emitted after it opens, so the docs say to open it before sending. Requests carry the API key header. [CMA-events]
- By default the agent's text arrives as buffered `agent.message` events, each one emitted after the model request that produced it completes. [CMA-events]
- **Event deltas** give live text. Opt in per connection with `event_deltas[]=agent.message`. The stream then sends `event_start` and `event_delta` (`content_delta`, keyed by `event_id` and `index`), and finally the buffered `agent.message`, which is the authoritative record. Under load, deltas may be shed, so a preview is only a prefix. For `agent.thinking` only `event_start` is sent. The wire format differs on purpose from Messages API streaming. The Python SDK ships an accumulator helper. [CMA-deltas]
- Tool events: `agent.tool_use` / `agent.tool_result` (built-in tools), `agent.mcp_tool_use` / `agent.mcp_tool_result`, and `agent.custom_tool_use`, which our code answers with `user.custom_tool_result`. Also `span.model_request_start/end`, `session.status_*`, `session.error` and `session.usage`. [CMA-ref]
- There is no replay on reconnect. The documented pattern is to open a new stream, list the event history (`GET /v1/sessions/{id}/events`), and skip IDs already seen. [CMA-events]
- The stream needs the Anthropic API key, so a browser can't connect to it directly. Our backend would relay it. (This is inferred from the auth headers. No page discusses browser clients.)

## 2. Per-learner workspaces and persistence across Sessions

Here "Session" means our domain Session (one sitting). CMA's `session` resource is a different thing. Which one maps to which is an open design question.

### SDK

- One agent session is one `claude` CLI subprocess, spawned by the SDK. It owns a shell, a working directory and JSONL transcripts on local disk. Each session gets its own directory through `cwd`. [SDK-host]
- Three kinds of state live on local disk: transcripts (`~/.claude/projects/` or `$CLAUDE_CONFIG_DIR/projects/`), `CLAUDE.md` memory files, and working-directory artifacts. None of them survive a container restart, a scale-down or a move to another node. [SDK-host]
- A `SessionStore` adapter mirrors transcripts to durable storage, and `resume=session_id` picks the session up again. The store mirrors transcripts only: `CLAUDE.md` and other working-directory files "need their own storage strategy, such as a mounted volume or an object-store sync". Mirror writes are best-effort, and a failed batch emits a `mirror_error` system message. [SDK-host]
- The documented session patterns are ephemeral, long-running (Python: `ClaudeSDKClient` holds a session open across turns), hybrid (containers hydrate from a `SessionStore`, which this pattern requires) and multi-agent container. [SDK-host]
- Multi-tenant isolation inside one container: pass `setting_sources=[]`, set `CLAUDE_CODE_DISABLE_AUTO_MEMORY=1`, give each tenant its own `CLAUDE_CONFIG_DIR` and `cwd`, and give each tenant its own store prefix. Auto memory, `~/.claude.json` and managed policy settings are read whatever `setting_sources` says. [SDK-host, SDK-features]

### CMA

- An environment is a reusable template. Each session gets its own fresh, isolated Linux container, even when sessions share an environment, and sessions share no filesystem state. [CMA-env]
- Within one CMA session, the conversation history is kept server-side. A session that goes idle keeps its history and sandbox. Messages can be sent to an `idle` session to continue it. [CMA-sessions, CMA-budgets, CMA-ops]
- Across CMA sessions there are three channels:
  - **Memory stores.** A workspace-scoped collection of text documents, mounted in the sandbox at `/mnt/memory/<store-name>/`. The agent reads and writes it with the ordinary file tools. Every change creates an immutable version, and the memories can be read and edited through the API or the Console. A store can only be attached at session creation. The cached skill reference says a session takes at most 8 stores; that figure was not seen on the live page. [CMA-memory]
  - **Files API uploads.** These are mounted read-only under `/mnt/session/uploads/`. [CMA-files, plus the cached skill reference]
  - **`/mnt/session/outputs/`.** Files the agent writes there are captured and can be downloaded through the Files API (`scope_id` = the session). Deleting a session permanently deletes the files it produced. [CMA-ops, CMA-files]
- A session stays until it is archived or deleted. "Sessions are stateful resources; transcripts persist until you delete them." CMA is not eligible for ZDR or HIPAA. [CMA-overview]
- Other options exist but are out of scope here: a `self_hosted` environment (the loop stays at Anthropic, tools run on our infrastructure, and memory stores are synced copies) and a fully self-hosted CMA service. [CMA-overview, CMA-memory]

## 3. How CLAUDE.md, slash commands and skills are loaded

### SDK

- `setting_sources` decides what loads from the filesystem. Leaving it out equals `["user", "project", "local"]`. `"project"` loads `<cwd>/CLAUDE.md` (or `<cwd>/.claude/CLAUDE.md`), `CLAUDE.md` files in parent directories, `.claude/rules/*.md`, project `settings.json` and hooks, and the skills, commands and subagents under `.claude/`. [SDK-features]
- Skills are discovered from `.claude/skills/<name>/SKILL.md`. Their descriptions load at start and their full content loads when invoked. The `skills` option (`"all"`, a list, or `[]`) sets which ones Claude may invoke. There is no programmatic API for registering skills: they must be files. [SDK-skills, SDK-features]
- Commands: a prompt that starts with `/<name>` dispatches a built-in command, a user-invocable skill, or a legacy `.claude/commands/*.md` file. `system/init` lists what is available in `slash_commands`. Commands that need an interactive terminal are not available. An unmatched `/<name>` goes to Claude as a normal message (since v2.1.274). [SDK-skills]
- In practice, the teaching files (CLAUDE.md, `.claude/commands`, `.claude/skills`) could be placed in a learner's `cwd` and loaded as a project. (Inferred from the load rules above; not tested.)

### CMA

- The agent object holds `system` (the system prompt), `tools`, `mcp_servers` and `skills`. It is versioned, and a session pins to a version. [CMA-overview, CMA-sessions]
- Skills come in two ways. They can be attached through the agent's `skills` array: Anthropic pre-built skills, or custom skills uploaded with `POST /v1/skills` as a directory with a `SKILL.md`. Or they can be loaded from a mounted GitHub repository's root `.claude/skills/<name>/`, scanned once at session start (cloud sandboxes only). Skills need the `read` tool. [CMA-skills, CMA-sessions]
- **CLAUDE.md: no CMA page found says a mounted repository's `CLAUDE.md` is loaded.** The documented way to give instructions is the agent's `system` field. A `system.message` event can append system context mid-session on supported models. [CMA-ops, CMA-ref]
- **Slash commands (`.claude/commands`): no CMA page found mentions them.** It is not confirmed that CMA dispatches `/<name>`.

## 4. Per-call token and cost reporting, and pre-call spend gates

### SDK

- Each `AssistantMessage` carries `usage` and `message_id` per step. Messages from parallel tool calls share an ID, so deduplicate. The per-step `output_tokens` is a placeholder; read output tokens from the result. [SDK-cost]
- `ResultMessage` carries cumulative `usage` (main loop only), `total_cost_usd` and `model_usage` (both include subagents). [SDK-cost]
- `total_cost_usd` is a **client-side estimate** from a price table bundled with the SDK: "Don't bill end users or trigger financial decisions from these fields." [SDK-cost]
- `max_budget_usd` stops the loop with `error_max_budget_usd`. The spend is checked **after** each model response, so it can overshoot by one response plus any running subagents. [SDK-loop]
- **No hook fires before each model call.** The Python hook events are `PreToolUse`, `PostToolUse`, `PostToolUseFailure`, `UserPromptSubmit`, `Stop`, `SubagentStart`, `SubagentStop`, `PreCompact`, `PermissionRequest` and others. `PostToolBatch` ("before the next model call") exists in TypeScript only. [SDK-hooks]
- `UserPromptSubmit` can block a prompt before it reaches Claude, by returning `decision: "block"`. That is a gate per learner turn, not per model call. [CC-hooks, SDK-hooks]
- Model calls can be sent through a proxy with `ANTHROPIC_BASE_URL`. The docs show this for injecting credentials. A proxy that refuses calls over a ceiling is not documented and would be our own build. [SDK-host, SDK-secure]

### CMA

- `span.model_request_end` carries `model_usage` (token counts) for each model request. [CMA-ref]
- `session.usage` gives cumulative tokens, `list_cost` (whole cents, at public list rates), `active_seconds` and web-search counts. The session object's `usage` field holds the same totals. [CMA-budgets, CMA-ref]
- **Session budget**: `budget: {type: "limit", max_list_cost: {amount: "<cents>", currency: "USD"}}`. The platform checks it **before each model request**. At the cap, the session pauses idle with `stop_reason: budget_reached`; a `user.message` then gets a 400. The request that crosses the cap still completes, so the overshoot is at most one request per thread. A budget can only be set at creation. Later it can be changed (to a value above the spend so far) or removed (one-way). It is priced at list rates, not contracted rates. [CMA-budgets, CMA-sessions]
- List cost counts model tokens at list price, web searches at $10 per 1,000, and **session running time at $0.08/hour**. [CMA-budgets]
- There is no hook in our code before each model call. The only pre-call gate is the platform budget, set per CMA session. Our ceilings for a learner per day and for the platform per day would have to be turned into per-session budgets, or enforced between turns. (Inferred.)

## 5. Concurrency limits and cold-start latency

### SDK

- Concurrency is bounded by host RAM, since each session is a subprocess: `agents per host = (host RAM - overhead) / per-session RAM ceiling`. The suggested starting point is 1 GiB RAM, 5 GiB disk and 1 CPU per agent, and memory grows with session length. [SDK-host]
- A minimal container costs about $0.05/hour, and token cost usually dominates. [SDK-host]
- Cold start: the cost of spawning the subprocess is real. TypeScript has `startup()` / `prewarm()` for pre-warming. In Python, `ClaudeSDKClient` keeps a session warm. **No latency figures are published.** [SDK-host]
- Model calls draw on the organisation's normal API rate limits. (General API fact; not restated on the SDK pages read.)

### CMA

- Rate limits per organisation: create endpoints at 300 requests/min and read endpoints (retrieve, list, stream) at 1,200 requests/min. Org spend limits and usage-tier rate limits also apply. [CMA-ref]
- Note: the cached `claude-api` skill reference lists a different table (environments at 60 RPM and 5 concurrent). The live reference page does not show this; the live page was used above.
- **No published limit on concurrent sessions** was found.
- Cold start: "the environment's sandbox starts provisioning as soon as the session is created, so the first tool call does not wait on it". `initial_events` creates the session and starts work in one call. **No latency figures are published.** [CMA-sessions]
- Sandbox specs: Ubuntu 24.04, x86_64, up to 8 GB memory and up to 10 GB disk. [CMA-sandbox]

## 6. Sandboxing of file and shell tools

### SDK

- The tools run wherever our process runs: built-in Read, Edit, Write, Glob, Grep and Bash, plus web tools. Isolation is our responsibility. The documented options are Claude Code's sandbox mode or `sandbox-runtime` (bubblewrap on Linux, with a proxy-based network allowlist), hardened Docker, gVisor, or Firecracker or QEMU VMs. [SDK-secure]
- Permission controls: `allowed_tools`, `disallowed_tools`, `permission_mode` (`default`, `acceptEdits`, `plan`, `dontAsk`, `auto`, `bypassPermissions`) and `PreToolUse` hooks. A hook that matches `Write|Edit` does not cover file writes made through Bash. [SDK-loop, SDK-hooks]
- Credentials: the docs recommend a proxy outside the boundary that injects them. [SDK-host, SDK-secure]

### CMA

- The tools (bash, read/write/edit/glob/grep, web search and fetch, MCP) run in an isolated Linux container that Anthropic manages. The agent loop runs on Anthropic's orchestration layer. [CMA-overview, CMA-sandbox]
- Networking is `limited` (an `allowed_hosts` list, plus optional package-manager and MCP hosts) or `unrestricted`. **An API create request that leaves out `networking` gets `unrestricted`.** Access is granted per host, not per operation. [CMA-env]
- Permission policies per tool: `always_allow` (the default for the agent toolset), `always_ask` or `auto`. [CMA-env, CMA-events]

## Open or unconfirmed points

1. **CMA and `CLAUDE.md`.** No page found says a CMA session loads `CLAUDE.md` from a mounted repository. It looks like its content would have to go into the agent's `system` field. Not confirmed.
2. **CMA and slash commands.** No CMA page documents `.claude/commands` or dispatching `/<name>`.
3. **How long a CMA sandbox lasts while idle.** A web search summary said idle sessions are checkpointed and sandbox state is kept for 30 days after creation. The pages fetched here (sessions, session operations, environments, budgets) did not contain that statement, so it is **unconfirmed**. They do confirm that an idle session keeps its "history and sandbox".
4. **Cold-start latency.** Neither product publishes figures. A measurement would need a prototype.
5. **CMA concurrent-session limit.** None published. The cached skill table (60 RPM, 5 concurrent for environments) conflicts with the live reference page.
6. **No per-model-call hook in the SDK.** A spend gate before each call would need an `ANTHROPIC_BASE_URL` proxy that we build, or must rely on `max_budget_usd` (checked after each response) and `UserPromptSubmit` (once per turn). The proxy approach is inferred, not documented for this purpose.
7. **The SDK's cost figure is an estimate.** `total_cost_usd` comes from a bundled price table. For authoritative spend, Anthropic points to org-level reporting. Whether that is good enough for the friendly block message is a product question.
8. **SDK `max_budget_usd` with subagents.** Third-party GitHub issues (claude-agent-sdk-python #1273, PR #1389) report that no `ResultMessage` arrives when the cap trips inside a subagent. These are not first-party docs; check against the pinned SDK version.
9. **CMA beta status.** Behaviour may change between releases [CMA-overview]. CMA is also not eligible for ZDR or HIPAA, and transcripts are kept until deleted.
10. **Mapping learner files to CMA storage.** Learner Profile, Course Outline and Progress must stay readable by our backend in their current formats. Memory stores can be read and edited through the API, but mapping our `sections/<tag>/<user_id>.md` files onto them was not checked.
