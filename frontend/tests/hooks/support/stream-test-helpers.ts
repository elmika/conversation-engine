import { vi } from "vitest";
import { renderHook } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { createElement, type ReactNode } from "react";
import { useStreamingChat } from "@/hooks/useStreamingChat";
import {
  appendConversationTurnStream,
  initSessionStream,
  rewindConversationStream,
} from "@/lib/api-client";

// Shared by the useStreamingChat hook tests. Each test file still calls
// vi.mock("@/lib/api-client") itself, so the stream functions below are mocks.

export const USER = "test-user-id";
export const CONV = "conv-1";
export const META = { conversation_id: CONV, prompt_slug: "course-session-core" };

const encoder = new TextEncoder();

export function frame(event: string, data: object): Uint8Array {
  return encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
}

/** Makes all three stream requests answer with the stream `make` builds from the request's signal. */
export function mockAllStreams(make: (signal: AbortSignal) => ReadableStream<Uint8Array>): void {
  for (const mock of [appendConversationTurnStream, rewindConversationStream, initSessionStream]) {
    vi.mocked(mock).mockImplementation(async (...args: unknown[]) =>
      make(args[args.length - 1] as AbortSignal)
    );
  }
}

/** Renders the hook inside a QueryClient and reports whether the messages were refetched. */
export function setup() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) =>
    createElement(QueryClientProvider, { client: queryClient }, children);
  const { result } = renderHook(() => useStreamingChat(USER), { wrapper });
  const refetchedMessages = () =>
    invalidate.mock.calls.some(([filters]) => {
      const key = filters?.queryKey ?? [];
      return key[0] === "messages" && key[1] === USER;
    });
  return { result, refetchedMessages };
}

type Hook = ReturnType<typeof useStreamingChat>;

/** The three ways a reply starts: a sent message, an edited message, a Session's opening. */
export const STARTS: Array<[string, (hook: Hook) => void]> = [
  ["a sent message", (h) => void h.sendMessage({ messages: [{ role: "user", content: "Hi" }] }, CONV)],
  ["an edited message", (h) => void h.rewindAndStream(CONV, 3, "Hi again", null)],
  ["a Session's opening", (h) => void h.initSession(null, null)],
];
