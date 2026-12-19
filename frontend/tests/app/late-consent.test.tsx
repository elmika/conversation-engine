import { useState } from "react";
import { beforeAll, beforeEach, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import Home from "@/app/page";
import { ChatShell } from "@/components/chat/ChatShell";
import { startOnboarding } from "@/lib/onboarding";
import { setCurrentUserId } from "@/lib/user-id";
import type { UserStatus } from "@/lib/types";
import { server } from "../mocks/server";
import { renderWithProviders } from "../utils";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const CHAT = `/u/${USER_ID}/chat`;

const NOTHING_YET: UserStatus = {
  has_profile: false,
  onboarding: { missing: ["user", "consent", "learner", "course"], awaiting_migration: false },
  course: null,
};
const WAITING_FOR_TUTOR: UserStatus = {
  has_profile: false,
  onboarding: { missing: [], awaiting_migration: false },
  course: { id: "course-1", tutor_engine: "agent", tutor_available: false },
};

/** Each wait spans several requests and a page change: over the default second on a busy machine. */
const PATIENT = { timeout: 4_000 };

/** The answers to the calls that start a conversation, in order. */
let starts: number[];

beforeAll(() => {
  // jsdom has no layout, so it doesn't implement this.
  Element.prototype.scrollIntoView = vi.fn();
});

beforeEach(() => {
  localStorage.clear();
  starts = [];
  let consented = false;
  server.use(
    http.get(`/api/u/${USER_ID}/status`, () =>
      HttpResponse.json(consented ? WAITING_FOR_TUTOR : NOTHING_YET)
    ),
    http.get(`/api/u/${USER_ID}/consent`, () =>
      HttpResponse.json({ consented, consented_at: consented ? "2026-12-19T09:00:00Z" : null })
    ),
    http.post("/api/onboarding", () => {
      consented = true;
      return HttpResponse.json(WAITING_FOR_TUTOR);
    }),
    http.post(`/api/u/${USER_ID}/conversations/init-stream`, () => {
      const status = consented ? 501 : 403;
      starts.push(status);
      return HttpResponse.json({ detail: "Refused" }, { status });
    })
  );
});

/** The two pages under one query client, as in the app: the router switches between them. */
function Pages() {
  const [path, setPath] = useState(CHAT);
  router.push.mockImplementation(setPath);
  router.replace.mockImplementation(setPath);
  return path === "/" ? <Home /> : <ChatShell userId={USER_ID} />;
}

it("shows the panel to someone who opened the chat first and accepted after", async () => {
  // What opening /new?engine=agent without accepting leaves behind.
  setCurrentUserId(USER_ID);
  startOnboarding(USER_ID, "agent");
  renderWithProviders(<Pages />);

  await userEvent.click(await screen.findByRole("checkbox", {}, PATIENT));
  expect(starts).toEqual([403]);
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));

  await waitFor(() => expect(router.replace).toHaveBeenCalledWith(CHAT), PATIENT);
  // Long enough for a call that shouldn't happen to arrive.
  await new Promise((resolve) => setTimeout(resolve, 50));
  expect(starts).toEqual([403]);
  expect(
    await screen.findByText(/Your tutor isn't available yet/, {}, PATIENT)
  ).toBeInTheDocument();
});
