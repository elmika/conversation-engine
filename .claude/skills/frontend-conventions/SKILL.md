---
name: frontend-conventions
description: "Next.js frontend structure (BFF route handlers, Zustand, TanStack Query, shadcn/ui) and its UX rules: no optimistic mutations, streaming auto-scroll behaviour, no dead-end error states. Use when editing anything under frontend/."
---

<!-- Moved verbatim from CLAUDE.md (issue #14). -->

## Frontend Architecture

Next.js 15 App Router frontend in `frontend/`. All API calls are proxied through BFF Route Handlers — the FastAPI URL is never exposed to the browser. See `docs/frontend.md` for full documentation.

```
frontend/
├── app/                   # Next.js App Router
│   ├── layout.tsx         # Root layout with QueryClientProvider
│   ├── page.tsx           # Redirect → /chat
│   ├── globals.css        # Tailwind + shadcn CSS variables
│   ├── providers.tsx      # QueryClientProvider
│   ├── chat/              # Chat interface pages
│   ├── history/           # Conversation browser
│   ├── admin/             # Prompt admin panel
│   └── api/               # BFF Route Handlers — proxy to FastAPI
│       ├── healthz/
│       ├── prompts/
│       ├── conversations/
│       └── conversations/[conversationId]/
├── components/
│   ├── ui/                # shadcn/ui primitives (button, input, select, …)
│   ├── chat/              # Chat-specific components
│   ├── history/           # History browser components
│   └── admin/             # Admin panel components
├── hooks/                 # TanStack Query + Zustand hooks
├── lib/
│   ├── utils.ts           # cn(), formatDate(), truncateId()
│   ├── types.ts           # TypeScript interfaces mirroring API schemas
│   ├── stream-parser.ts   # async generator: ReadableStream → typed SSE events
│   └── api-client.ts      # Typed fetch wrappers for BFF routes
└── tests/                 # Vitest + Testing Library + MSW
```

**Key decisions:**
- **BFF pattern**: Route Handlers read `FASTAPI_URL` server-side; clients use relative `/api/...` URLs
- **Streaming**: BFF pipes `upstream.body` (ReadableStream) directly — no manual chunking
- **State**: Zustand for UI state (active conversation, sidebar); TanStack Query for server state
- **shadcn/ui**: Components live in `components/ui/` as source — edit freely, not managed by CLI

**Components don't call the API:** a component or page (`components/**`, `app/**` outside
`app/api/`) doesn't import `@/lib/api-client` or a BFF route, and doesn't call `fetch`. It goes
through a hook in `hooks/` (TanStack Query), which calls the BFF. ESLint enforces it
(`no-restricted-imports`, `no-restricted-globals`), and so does the edit hook. The files that did
this when the rule came in are listed in `frontend/lint-exemptions.json`. The list only shrinks: when
you move a file's calls into a hook, take it off the list and out of `FROZEN_API_IMPORT` in
`tests/test_frontend_lint_contract.py`.

**Mutation UX rule:** All user-triggered mutations (create, update, delete, enable, disable, rename…) must wait for the HTTP round-trip before updating the UI. Do **not** use optimistic updates. Instead, disable the triggering control and show a visible loading indicator (spinner or `isPending` prop) for the duration of the request. The UI updates only after the server confirms success. This prevents the confusion of controls that appear to do nothing, or records that disappear after a delay.

**Streaming scroll rule:** When auto-scrolling during token streaming, always use `behavior: "auto"` (instant jump), never `behavior: "smooth"`. Smooth animations restart on every chunk and actively fight user scroll gestures — the animation outruns the `scroll` event, so intent-detection fires too late. Use proactive intent detection (`wheel`/`touchmove`/`keydown`) rather than position-threshold detection, and re-engage following only when the user returns to the bottom. Once the current message grows taller than the visible area, stop auto-following for the rest of that message even if the reader hasn't scrolled — continuing to chase the tail otherwise yanks the text they're reading (the start of the message) out of view on every chunk. Reset this freeze for each new message so short replies still snap into view immediately.

**No dead ends rule:** Any error state a learner can reach during normal use (a 403 mid-session, an unrecognized URL, a failed mutation) must have a way back to a working screen — never just an error banner with no next step. When the recovery path is a redirect to another screen that already handles the situation (e.g. `/` re-showing the consent gate), suppress the raw error from ever rendering first; a screen that's about to navigate away shouldn't flash the technical failure message before it does.
