import { describe, it, expect, vi } from "vitest";
import { act, waitFor } from "@testing-library/react";
import { CUT_OFF_MESSAGE } from "@/lib/stream-parser";
import { META, STARTS, frame, mockAllStreams, setup } from "./support/stream-test-helpers";

// A stream that closes cleanly before its `done` event was cut off: the reply isn't complete,
// so the hook reports an error, keeps the text it got, and refetches the messages (#66).

vi.mock("@/lib/api-client");

function cutStream(): ReadableStream<Uint8Array> {
  return new ReadableStream({
    start(controller) {
      controller.enqueue(frame("meta", META));
      controller.enqueue(frame("chunk", { delta: "Let's look at" }));
      controller.enqueue(frame("chunk", { delta: " how pandas reads a file." }));
      controller.close();
    },
  });
}

describe("useStreamingChat: a stream cut off before done (#66)", () => {
  it.each(STARTS)("during %s, reports the cut-off and refetches", async (_name, start) => {
    mockAllStreams(() => cutStream());
    const { result, refetchedMessages } = setup();

    act(() => start(result.current));

    await waitFor(() => expect(result.current.status).toBe("error"));
    expect(result.current.errorMessage).toBe(CUT_OFF_MESSAGE);
    expect(result.current.partialText).toBe("Let's look at how pandas reads a file.");
    expect(refetchedMessages()).toBe(true);
  });
});
