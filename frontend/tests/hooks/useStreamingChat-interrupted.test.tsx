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

// A reply that doesn't finish (Stop, or an error) leaves the learner's message on screen with the
// temporary id ChatShell gave it. The hook refetches the messages so the real ids replace it, and
// an edit then rewinds the right message instead of adding a copy (#64).

vi.mock("@/lib/api-client");

const USER = "test-user-id";
const CONV = "conv-1";
const encoder = new TextEncoder();

function frame(event: string, data: object): Uint8Array {
  return encoder.encode(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`);
}

/** A stream that sends its first delta and then stays open until the request is aborted. */
function openStream(signal: AbortSignal): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(frame("meta", { conversation_id: CONV, prompt_slug: "course-session-core" }));
      controller.enqueue(frame("chunk", { delta: "Let's look at" }));
      signal.addEventListener("abort", () =>
        controller.error(new DOMException("The user aborted a request.", "AbortError"))
      );
    },
  });
}

function setup() {
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  const invalidate = vi.spyOn(queryClient, "invalidateQueries");
  const wrapper = ({ children }: { children: ReactNode }) => (
    <QueryClientProvider client={queryClient}>{children}</QueryClientProvider>
  );
  const { result } = renderHook(() => useStreamingChat(USER), { wrapper });
  const refetchedMessages = () =>
    invalidate.mock.calls.some(([filters]) => {
      const key = filters?.queryKey ?? [];
      return key[0] === "messages" && key[1] === USER;
    });
  return { result, refetchedMessages };
}

type Hook = ReturnType<typeof useStreamingChat>;

const STARTS: Array<[string, (hook: Hook) => void]> = [
  ["a sent message", (h) => void h.sendMessage({ messages: [{ role: "user", content: "Hi" }] }, CONV)],
  ["an edited message", (h) => void h.rewindAndStream(CONV, 3, "Hi again", null)],
  ["a Session's opening", (h) => void h.initSession(null, null)],
];

describe("useStreamingChat: a reply that doesn't finish refetches the messages (#64)", () => {
  it.each(STARTS)("Stop during %s goes idle and refetches", async (_name, start) => {
    for (const mock of [appendConversationTurnStream, rewindConversationStream, initSessionStream]) {
      vi.mocked(mock).mockImplementation(async (...args: unknown[]) =>
        openStream(args[args.length - 1] as AbortSignal)
      );
    }
    const { result, refetchedMessages } = setup();

    act(() => start(result.current));
    await waitFor(() => expect(result.current.partialText).toBe("Let's look at"));
    act(() => result.current.cancel());

    await waitFor(() => expect(result.current.status).toBe("idle"));
    expect(result.current.partialText).toBe("Let's look at");
    expect(refetchedMessages()).toBe(true);
  });

  it("an error event during a sent message refetches", async () => {
    vi.mocked(appendConversationTurnStream).mockResolvedValue(
      new ReadableStream({
        start(controller) {
          controller.enqueue(frame("meta", { conversation_id: CONV, prompt_slug: "course-session-core" }));
          controller.enqueue(frame("done", { error: { message: "LLM failed", status_code: 502 } }));
          controller.close();
        },
      })
    );
    const { result, refetchedMessages } = setup();

    act(() => void result.current.sendMessage({ messages: [{ role: "user", content: "Hi" }] }, CONV));

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(refetchedMessages()).toBe(true);
  });

  it("a failed request during an edited message refetches", async () => {
    vi.mocked(rewindConversationStream).mockRejectedValue(new Error("Network down"));
    const { result, refetchedMessages } = setup();

    act(() => void result.current.rewindAndStream(CONV, 3, "Hi again", null));

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.errorMessage).toBe("Network down");
    expect(refetchedMessages()).toBe(true);
  });
});
