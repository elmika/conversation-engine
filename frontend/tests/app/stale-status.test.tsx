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

// Someone with an Agent invite opens the chat before they have a Consent, so the chat caches a
// status that says nothing exists. Once they have one, the API lets a conversation start even
// without a Course (#111), so a chat that trusts the cached status starts a Scripted one.

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const CHAT = `/u/${USER_ID}/chat`;
const PANEL = /Your tutor isn't available yet/;

/** What the API holds for this person. */
let consented: boolean;
let hasCourse: boolean;
/** The answers to the calls that start a conversation, in order. */
let starts: number[];

function currentStatus(): UserStatus {
  if (hasCourse) {
    return {
      has_profile: false,
      onboarding: { missing: [], awaiting_migration: false },
      course: { id: "course-1", tutor_engine: "agent", tutor_available: false },
    };
  }
  return {
    has_profile: false,
    onboarding: {
      missing: consented ? ["learner", "course"] : ["user", "consent", "learner", "course"],
      awaiting_migration: false,
    },
    course: null,
  };
}

beforeAll(() => {
  // jsdom has no layout, so it doesn't implement this.
  Element.prototype.scrollIntoView = vi.fn();
});

beforeEach(() => {
  localStorage.clear();
  consented = false;
  hasCourse = false;
  starts = [];
  server.use(
    http.get(`/api/u/${USER_ID}/status`, () => HttpResponse.json(currentStatus())),
    http.get(`/api/u/${USER_ID}/consent`, () =>
      HttpResponse.json({ consented, consented_at: consented ? "2026-12-19T09:00:00Z" : null })
    ),
    http.post(`/api/u/${USER_ID}/conversations/init-stream`, () => {
      starts.push(consented ? 200 : 403);
      if (!consented) return HttpResponse.json({ detail: "Consent required" }, { status: 403 });
      return new HttpResponse(
        'event: meta\ndata: {"conversation_id":"c1","prompt_slug":"user-profile-collection"}\n\n',
        { headers: { "Content-Type": "text/event-stream" } }
      );
    })
  );
  // What opening /new?engine=agent without accepting leaves behind.
  setCurrentUserId(USER_ID);
  startOnboarding(USER_ID, "agent");
});

/** The two pages under one query client, as in the app, with the nav's Chat link. */
function Pages() {
  const [path, setPath] = useState(CHAT);
  router.push.mockImplementation(setPath);
  router.replace.mockImplementation(setPath);
  return (
    <>
      <button onClick={() => setPath(CHAT)}>Chat tab</button>
      {path === "/" ? <Home /> : <ChatShell userId={USER_ID} />}
    </>
  );
}

/** Accept on "/" while the API saves the Consent and then fails, and go to the chat anyway. */
async function acceptThenOpenChat() {
  await userEvent.click(await screen.findByRole("checkbox"));
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
  await screen.findByText(/Couldn't save your consent/);
  await userEvent.click(screen.getByRole("button", { name: "Chat tab" }));
}

/** The chat ends up showing `text`, and the only start was the one refused before the Consent. */
async function expectNothingStartedAndShown(text: RegExp) {
  await waitFor(() =>
    expect({ starts, shown: screen.queryByText(text) !== null }).toEqual({
      starts: [403],
      shown: true,
    })
  );
}

it("completes the missing steps when accepting saved the Consent and then failed", async () => {
  server.use(
    http.post("/api/onboarding", () => {
      if (!consented) {
        consented = true;
        return HttpResponse.json({ detail: "The Learner call failed" }, { status: 500 });
      }
      hasCourse = true;
      return HttpResponse.json(currentStatus());
    })
  );
  renderWithProviders(<Pages />);

  await acceptThenOpenChat();

  await expectNothingStartedAndShown(PANEL);
});

it("shows the error when completing the missing steps fails again", async () => {
  server.use(
    http.post("/api/onboarding", () => {
      consented = true;
      return HttpResponse.json({ detail: "The Learner call failed" }, { status: 500 });
    })
  );
  renderWithProviders(<Pages />);

  await acceptThenOpenChat();

  await expectNothingStartedAndShown(/We couldn't finish setting up your course/);
});

it("asks for the status again when the Consent was given in another tab", async () => {
  server.use(
    http.get(`/api/u/${USER_ID}/consent`, () => {
      // The other tab finishes while this one is on its way to "/".
      consented = true;
      hasCourse = true;
      return HttpResponse.json({ consented, consented_at: "2026-12-19T09:00:00Z" });
    })
  );
  renderWithProviders(<Pages />);

  await expectNothingStartedAndShown(PANEL);
  expect(router.replace).toHaveBeenCalledWith(CHAT);
});
