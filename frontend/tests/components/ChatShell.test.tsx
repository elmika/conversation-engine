import { beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import type { ReactElement } from "react";
import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import { ChatShell } from "@/components/chat/ChatShell";
import type { UserStatus } from "@/lib/types";
import { server } from "../mocks/server";
import { renderWithProviders } from "../utils";

const router = vi.hoisted(() => ({ push: vi.fn(), replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const NEW_CONVERSATION = "new-conversation";
const SCRIPTED_COURSE = { id: "course-1", tutor_engine: "scripted", tutor_available: true } as const;

const ONBOARDED: UserStatus = {
  has_profile: false,
  onboarding: { missing: [], awaiting_migration: false },
  course: SCRIPTED_COURSE,
};
const NO_COURSE: UserStatus = {
  has_profile: false,
  onboarding: { missing: ["learner", "course"], awaiting_migration: false },
  course: null,
};

/** The calls that create something, in the order they arrive. */
let calls: string[];

beforeAll(() => {
  // jsdom has no layout, so it doesn't implement this.
  Element.prototype.scrollIntoView = vi.fn();
});

beforeEach(() => {
  localStorage.clear();
  router.push.mockClear();
  router.replace.mockClear();
  calls = [];
  server.use(
    http.post(`/api/u/${USER_ID}/conversations/init-stream`, () => {
      calls.push("init");
      return sse("meta", { conversation_id: NEW_CONVERSATION, prompt_slug: "any" });
    }),
    http.post(`/api/u/${USER_ID}/conversations/stream`, () => {
      calls.push("create");
      return sse("meta", { conversation_id: NEW_CONVERSATION, prompt_slug: "any" });
    })
  );
});

function sse(event: string, data: object) {
  return new HttpResponse(`event: ${event}\ndata: ${JSON.stringify(data)}\n\n`, {
    headers: { "Content-Type": "text/event-stream" },
  });
}

function statusIs(status: UserStatus) {
  server.use(http.get(`/api/u/${USER_ID}/status`, () => HttpResponse.json(status)));
}

/** Completing onboarding waits until the test answers it. */
function holdCompletion() {
  let answer!: (response: Response) => void;
  const answered = new Promise<Response>((resolve) => (answer = resolve));
  server.use(
    http.post("/api/onboarding", async () => {
      calls.push("complete");
      return (await answered) as HttpResponse<null>;
    })
  );
  return { answerWith: (status: UserStatus) => answer(HttpResponse.json(status)) };
}

function completionAnswers(body: object, status = 200) {
  server.use(
    http.post("/api/onboarding", () => {
      calls.push("complete");
      return HttpResponse.json(body, { status });
    })
  );
}

const WAITING_FOR_TUTOR: UserStatus = {
  ...ONBOARDED,
  course: { id: "course-1", tutor_engine: "agent", tutor_available: false },
};
const NOT_AVAILABLE =
  "Your tutor isn't available yet. We're still getting it ready. Bookmark this page and come back soon: your place is saved.";
const COMPLETION_ERROR = "We couldn't finish setting up your course. Please try again.";
const input = () => screen.getByPlaceholderText("Type a message…");
const newConversationButtons = () => screen.getAllByTitle("New conversation");

/** Long enough for a call that shouldn't happen to arrive. */
const settle = () => new Promise((resolve) => setTimeout(resolve, 50));

describe("a Course whose tutor isn't available", () => {
  async function expectPanelAndNothingStarted(expectedCalls: string[]) {
    expect(await screen.findByText(NOT_AVAILABLE)).toBeInTheDocument();
    await settle();
    expect(calls).toEqual(expectedCalls);
    newConversationButtons().forEach((button) => expect(button).toBeDisabled());
    expect(input()).toBeDisabled();
  }

  it("shows the panel and starts nothing", async () => {
    statusIs(WAITING_FOR_TUTOR);
    renderWithProviders(<ChatShell userId={USER_ID} />);

    await expectPanelAndNothingStarted([]);
  });

  it("shows the panel straight after completing created that Course", async () => {
    // The status stays stale on purpose: what completing returns has to be enough.
    statusIs(NO_COURSE);
    completionAnswers(WAITING_FOR_TUTOR);
    renderWithProviders(<ChatShell userId={USER_ID} />);

    await expectPanelAndNothingStarted(["complete"]);
  });

  it("keeps the panel on Check again, and starts once the tutor is available", async () => {
    statusIs(WAITING_FOR_TUTOR);
    renderWithProviders(<ChatShell userId={USER_ID} />);
    const checkAgain = await screen.findByRole("button", { name: "Check again" });

    await userEvent.click(checkAgain);
    await waitFor(() => expect(checkAgain).toBeEnabled());
    await expectPanelAndNothingStarted([]);

    statusIs({ ...WAITING_FOR_TUTOR, course: { ...WAITING_FOR_TUTOR.course!, tutor_available: true } });
    await userEvent.click(checkAgain);
    await waitFor(() => expect(calls).toEqual(["init"]));
    expect(screen.queryByText(NOT_AVAILABLE)).not.toBeInTheDocument();
  });
});

describe("starting from an existing conversation", () => {
  const CONVERSATION = "conversation-1";

  function conversationIs(promptSlug: string, endedAt: string | null) {
    const messages = [1, 2, 3, 4].map((id) => ({
      id,
      role: "user",
      content: `Answer ${id}`,
      created_at: "2026-12-19T09:00:00Z",
    }));
    server.use(
      http.get(`/api/u/${USER_ID}/conversations/${CONVERSATION}/messages`, () =>
        HttpResponse.json({
          conversation_id: CONVERSATION,
          prompt_slug: promptSlug,
          ended_at: endedAt,
          messages,
        })
      ),
      http.get(`/api/u/${USER_ID}/conversations/${CONVERSATION}/summary`, () =>
        HttpResponse.json({ detail: "No summary" }, { status: 404 })
      ),
      http.post(`/api/u/${USER_ID}/conversations/${CONVERSATION}/complete-setup`, () => {
        calls.push("complete-setup");
        // From here on, only what the page itself cached is left to go by.
        server.use(
          http.get(`/api/u/${USER_ID}/status`, () => HttpResponse.json({}, { status: 500 }))
        );
        return HttpResponse.json({ status: "ok" });
      })
    );
  }

  /** Both pages share one cache, as they do in the app. */
  function openConversation() {
    const client = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const page = (shell: ReactElement) => (
      <QueryClientProvider client={client}>{shell}</QueryClientProvider>
    );
    const { rerender } = render(
      page(<ChatShell key="conversation" userId={USER_ID} conversationId={CONVERSATION} />)
    );
    return {
      cachedStatus: () => client.getQueryData(["user-status", USER_ID]),
      openFreshChat: () => rerender(page(<ChatShell key="fresh" userId={USER_ID} />)),
    };
  }

  const clickLetsStart = async () =>
    userEvent.click(await screen.findByRole("button", { name: "Let's start" }));

  it("Let's start opens the first Session, and the cached status keeps its Course", async () => {
    statusIs(ONBOARDED);
    conversationIs("user-profile-collection", null);
    const { cachedStatus } = openConversation();
    await waitFor(() => expect(cachedStatus()).toEqual(ONBOARDED));
    await clickLetsStart();

    await waitFor(() => expect(calls).toEqual(["complete-setup", "init"]));
    expect(cachedStatus()).toEqual({ ...ONBOARDED, has_profile: true });
  });

  it("Let's start goes through the fresh chat when a step is missing, which completes it first", async () => {
    statusIs(NO_COURSE);
    completionAnswers({ ...ONBOARDED, has_profile: true });
    conversationIs("user-profile-collection", null);
    const { cachedStatus, openFreshChat } = openConversation();
    await waitFor(() => expect(cachedStatus()).toEqual(NO_COURSE));
    await clickLetsStart();

    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/u/${USER_ID}/chat`));
    await settle();
    expect(calls).toEqual(["complete-setup"]);

    openFreshChat();
    await waitFor(() => expect(calls).toEqual(["complete-setup", "complete", "init"]));
  });

  it("New conversation goes through the fresh chat when a step is missing, which completes it first", async () => {
    statusIs({ ...NO_COURSE, has_profile: true });
    completionAnswers({ ...ONBOARDED, has_profile: true });
    conversationIs("course-session-core", "2026-12-19T10:00:00Z");
    const { cachedStatus, openFreshChat } = openConversation();
    await waitFor(() => expect(cachedStatus()).toBeDefined());
    await userEvent.click(await screen.findByRole("button", { name: "Start new session" }));

    await waitFor(() => expect(router.push).toHaveBeenCalledWith(`/u/${USER_ID}/chat`));
    await settle();
    expect(calls).toEqual([]);

    openFreshChat();
    await waitFor(() => expect(calls).toEqual(["complete", "init"]));
  });
});

describe("missing onboarding steps", () => {
  it("are completed once, and nothing can start before that returns", async () => {
    statusIs(NO_COURSE);
    const completion = holdCompletion();
    renderWithProviders(<ChatShell userId={USER_ID} />);

    await waitFor(() => expect(calls).toEqual(["complete"]));
    await settle();
    expect(calls).toEqual(["complete"]);
    expect(input()).toBeDisabled();
    newConversationButtons().forEach((button) => expect(button).toBeDisabled());

    completion.answerWith(ONBOARDED);
    await waitFor(() =>
      expect(router.push).toHaveBeenCalledWith(`/u/${USER_ID}/chat/${NEW_CONVERSATION}`)
    );
    expect(calls).toEqual(["complete", "init"]);
  });

  it("show an error and start nothing when completing fails, until Try again works", async () => {
    statusIs(NO_COURSE);
    completionAnswers({ detail: "Oops" }, 500);
    renderWithProviders(<ChatShell userId={USER_ID} />);

    expect(await screen.findByText(COMPLETION_ERROR)).toBeInTheDocument();
    await settle();
    expect(calls).toEqual(["complete"]);
    expect(input()).toBeDisabled();

    completionAnswers(ONBOARDED);
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    await waitFor(() => expect(calls).toEqual(["complete", "complete", "init"]));
    expect(screen.queryByText(COMPLETION_ERROR)).not.toBeInTheDocument();
  });

  it("show the error, without trying again alone, when a step is still missing afterwards", async () => {
    statusIs(NO_COURSE);
    completionAnswers(NO_COURSE);
    renderWithProviders(<ChatShell userId={USER_ID} />);

    expect(await screen.findByText(COMPLETION_ERROR)).toBeInTheDocument();
    await settle();
    expect(calls).toEqual(["complete"]);
  });

  it.each([
    ["the User", ["user", "consent", "learner", "course"]],
    ["the Consent", ["consent", "learner", "course"]],
  ] as const)("go to the consent gate, completing nothing, without %s", async (_, missing) => {
    statusIs({ ...NO_COURSE, onboarding: { missing: [...missing], awaiting_migration: false } });
    completionAnswers(ONBOARDED);
    server.use(
      http.post(`/api/u/${USER_ID}/conversations/init-stream`, () => {
        calls.push("init");
        return HttpResponse.json({ detail: { code: "consent_required" } }, { status: 403 });
      })
    );
    renderWithProviders(<ChatShell userId={USER_ID} />);

    await waitFor(() => expect(router.push).toHaveBeenCalledWith("/"));
    await settle();
    expect(calls).toEqual(["init"]);
  });

  it("are left alone for someone awaiting migration, whose Setup starts as before", async () => {
    statusIs({
      has_profile: false,
      onboarding: { missing: [], awaiting_migration: true },
      course: null,
    });
    completionAnswers(ONBOARDED);
    renderWithProviders(<ChatShell userId={USER_ID} />);

    await waitFor(() => expect(calls).toEqual(["init"]));
    await settle();
    expect(calls).toEqual(["init"]);
  });
});
