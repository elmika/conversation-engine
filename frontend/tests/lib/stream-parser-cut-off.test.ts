import { describe, it, expect } from "vitest";
import { CUT_OFF_MESSAGE, StreamCutOffError, untilDone } from "@/lib/stream-parser";
import type { SSEEvent } from "@/lib/types";

// Every reply stream ends with a `done` event. One that closes without it was cut off (#66).

async function* events(...list: SSEEvent[]): AsyncGenerator<SSEEvent> {
  yield* list;
}

const META: SSEEvent = { event: "meta", data: { conversation_id: "c1", prompt_slug: "core" } };
const CHUNK: SSEEvent = { event: "chunk", data: { delta: "Let's look" } };
const DONE: SSEEvent = { event: "done", data: { conversation_id: "c1", assistant_message: "Let's look" } };

async function collect(source: AsyncIterable<SSEEvent>): Promise<string[]> {
  const seen: string[] = [];
  for await (const event of source) seen.push(event.event);
  return seen;
}

describe("untilDone", () => {
  it("passes every event through when the stream ends with done", async () => {
    expect(await collect(untilDone(events(META, CHUNK, DONE)))).toEqual(["meta", "chunk", "done"]);
  });

  it("throws StreamCutOffError when the stream closes before done", async () => {
    const seen: string[] = [];
    const run = async () => {
      for await (const event of untilDone(events(META, CHUNK))) seen.push(event.event);
    };
    await expect(run()).rejects.toThrow(StreamCutOffError);
    expect(seen).toEqual(["meta", "chunk"]);
  });

  it("gives the cut-off error the message the chat shows", () => {
    expect(new StreamCutOffError().message).toBe(CUT_OFF_MESSAGE);
  });

  it("doesn't throw when the reader stops early (Stop breaks out of the loop)", async () => {
    const run = async () => {
      for await (const event of untilDone(events(META, CHUNK))) if (event.event === "chunk") break;
    };
    await expect(run()).resolves.toBeUndefined();
  });
});
