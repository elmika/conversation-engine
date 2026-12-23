import { describe, it, expect, vi } from "vitest";
import { renderHook, act, waitFor } from "@testing-library/react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import type { ReactNode } from "react";
import { useStreamingChat } from "@/hooks/useStreamingChat";
import {
  appendConversationTurnStream,
  initSessionStream,
  rewindConversationStream,
} from "@/lib/api-client";
import { CUT_OFF_MESSAGE } from "@/lib/stream-parser";

// A stream that closes cleanly before its `done` event was cut off: the reply isn't complete,
// so the hook reports an error, keeps the text it got, and refetches the messages (#66).

vi.mock("@/lib/api-client");

const USER = "test-user-id";
const CONV = "conv-1";
const encoder = new TextEncoder();

function cutStream(): ReadableStream<Uint8Array> {
  const frames = [
    ["meta", { conversation_id: CONV, prompt_slug: "course-session-core" }],
    ["chunk", { delta: "Let's look at" }],
    ["chunk", { delta: " how pandas reads a file." }],
  ] as const;
  return new ReadableStream({
    start(controller) {
      for (const [event, data] of frames) {
        controller.enqueue(encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`));
      }
      controller.close();
    },
  });
}

type Hook = ReturnType<typeof useStreamingChat>;

const STARTS: Array<[string, (hook: Hook) => void]> = [
  ["a sent message", (h) => void h.sendMessage({ messages: [{ role: "user", content: "Hi" }] }, CONV)],
  ["an edited message", (h) => void h.rewindAndStream(CONV, 3, "Hi again", null)],
  ["a Session's opening", (h) => void h.initSession(null, null)],
];

describe("useStreamingChat: a stream cut off before done (#66)", () => {
  it.each(STARTS)("during %s, reports the cut-off and refetches", async (_name, start) => {
    for (const mock of [appendConversationTurnStream, rewindConversationStream, initSessionStream]) {
      vi.mocked(mock).mockImplementation(async () => cutStream());
    }
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const invalidate = vi.spyOn(queryClient, "invalidateQueries");
    const wrapper = ({ children }: { children: ReactNode }) => (
      <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
    );
    const { result } = renderHook(() => useStreamingChat(USER), { wrapper });

    act(() => start(result.current));

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.errorMessage).toBe(CUT_OFF_MESSAGE);
    expect(result.current.partialText).toBe("Let's look at how pandas reads a file.");
    const keys = invalidate.mock.calls.map(([filters]) => filters?.queryKey ?? []);
    expect(keys.some((key) => key[0] === "messages" && key[1] === USER)).toBe(true);
  });
});
