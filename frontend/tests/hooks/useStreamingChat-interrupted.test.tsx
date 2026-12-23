import { describe, it, expect, vi } from "vitest";
import { act, waitFor } from "@testing-library/react";
import { appendConversationTurnStream, rewindConversationStream } from "@/lib/api-client";
import { CONV, META, STARTS, frame, mockAllStreams, setup } from "./support/stream-test-helpers";

// A reply that doesn't finish (Stop, or an error) leaves the learner's message on screen with the
// temporary id ChatShell gave it. The hook refetches the messages so the real ids replace it, and
// an edit then rewinds the right message instead of adding a copy (#64).

vi.mock("@/lib/api-client");

/** A stream that sends its first delta and then stays open until the request is aborted. */
function openStream(signal: AbortSignal): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(frame("meta", META));
      controller.enqueue(frame("chunk", { delta: "Let's look at" }));
      signal.addEventListener("abort", () =>
        controller.error(new DOMException("The user aborted a request.", "AbortError"))
      );
    },
  });
}

describe("useStreamingChat: a reply that doesn't finish refetches the messages (#64)", () => {
  it.each(STARTS)("Stop during %s goes idle and refetches", async (_name, start) => {
    mockAllStreams(openStream);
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
          controller.enqueue(frame("meta", META));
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
