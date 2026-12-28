import { describe, it, expect } from "vitest";
import { render, screen } from "@testing-library/react";
import { StreamErrorBanner } from "@/components/chat/StreamErrorBanner";
import { CUT_OFF_MESSAGE } from "@/lib/stream-parser";
import type { Message } from "@/lib/types";

// The chat's error banner for a reply that failed. A cut-off reply's banner goes away once the
// refetched list has a finished reply after the learner's message (#66).

const asked: Message[] = [
  { id: 1, role: "assistant", content: "Welcome back.", created_at: "2026-12-23T10:00:00Z" },
  { id: 2, role: "user", content: "How do I load a CSV?", created_at: "2026-12-23T10:00:05Z" },
];
const answered: Message[] = [
  ...asked,
  { id: 3, role: "assistant", content: "Use read_csv.", created_at: "2026-12-23T10:00:09Z" },
];

describe("StreamErrorBanner", () => {
  it("shows the error of a failed reply", () => {
    render(<StreamErrorBanner status="error" errorMessage="LLM failed" errorStatus={502} messages={asked} />);
    expect(screen.getByText("LLM failed")).toBeInTheDocument();
  });

  it("shows nothing for a 403, which redirects to the consent screen", () => {
    const { container } = render(
      <StreamErrorBanner status="error" errorMessage="API error 403" errorStatus={403} messages={asked} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("shows nothing when the reply didn't fail", () => {
    const { container } = render(
      <StreamErrorBanner status="done" errorMessage={null} errorStatus={null} messages={answered} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("shows the cut-off while the learner's message has no reply", () => {
    render(<StreamErrorBanner status="error" errorMessage={CUT_OFF_MESSAGE} errorStatus={null} messages={asked} />);
    expect(screen.getByText(CUT_OFF_MESSAGE)).toBeInTheDocument();
  });

  it("hides the cut-off once the refetched list has a reply after the learner's message", () => {
    const { container } = render(
      <StreamErrorBanner status="error" errorMessage={CUT_OFF_MESSAGE} errorStatus={null} messages={answered} />
    );
    expect(container).toBeEmptyDOMElement();
  });

  it("keeps any other error even when the list ends with a reply", () => {
    render(<StreamErrorBanner status="error" errorMessage="LLM failed" errorStatus={502} messages={answered} />);
    expect(screen.getByText("LLM failed")).toBeInTheDocument();
  });
});
