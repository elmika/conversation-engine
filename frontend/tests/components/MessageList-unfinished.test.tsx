import { describe, it, expect, vi, beforeEach } from "vitest";
import { render, screen } from "@testing-library/react";
import { MessageList } from "@/components/chat/MessageList";
import type { Message } from "@/lib/types";

// A Tutor reply that ended before it finished stays on screen, marked as unfinished (#65).

beforeEach(() => {
  window.HTMLElement.prototype.scrollIntoView = vi.fn();
});

const asked: Message[] = [
  { id: 1, role: "assistant", content: "Welcome back.", created_at: "2026-12-23T10:00:00Z" },
  { id: 2, role: "user", content: "How do I load a CSV?", created_at: "2026-12-23T10:00:05Z" },
];

describe("MessageList, a reply the learner stopped", () => {
  it("keeps the text streamed so far, marked as stopped, without a Copy button", () => {
    render(
      <MessageList messages={asked} isLoading={false} streamStatus="idle" partialText="Let's look at how pandas" />
    );
    expect(screen.getByText("Let's look at how pandas")).toBeInTheDocument();
    expect(screen.getByText("You stopped this reply.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Copy" })).toHaveLength(1); // the opening only
  });

  it("shows nothing extra once the server's list has a reply after the learner's message", () => {
    const answered: Message[] = [
      ...asked,
      { id: 3, role: "assistant", content: "Use read_csv.", created_at: "2026-12-23T10:00:09Z" },
    ];
    render(
      <MessageList messages={answered} isLoading={false} streamStatus="idle" partialText="Let's look at how pandas" />
    );
    expect(screen.queryByText("Let's look at how pandas")).not.toBeInTheDocument();
    expect(screen.queryByText("You stopped this reply.")).not.toBeInTheDocument();
  });

  it("keeps the text of a reply that failed, marked as unfinished, without a Copy button (#66)", () => {
    render(
      <MessageList messages={asked} isLoading={false} streamStatus="error" partialText="Let's look at how pandas" />
    );
    expect(screen.getByText("Let's look at how pandas")).toBeInTheDocument();
    expect(screen.getByText("This reply didn't finish.")).toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: "Copy" })).toHaveLength(1); // the opening only
  });

  it("shows nothing extra on a fresh chat", () => {
    render(<MessageList messages={asked} isLoading={false} streamStatus="idle" partialText="" />);
    expect(screen.queryByText("You stopped this reply.")).not.toBeInTheDocument();
  });
});
