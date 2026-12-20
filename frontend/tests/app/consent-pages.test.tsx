import { beforeEach, describe, expect, it, vi } from "vitest";
import { screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { http, HttpResponse } from "msw";
import Home from "@/app/page";
import NewUserPage from "@/app/new/page";
import { getStoredUserId, setCurrentUserId } from "@/lib/user-id";
import type { OnboardingRequest } from "@/lib/types";
import { server } from "../mocks/server";
import { renderWithProviders } from "../utils";

const router = vi.hoisted(() => ({ replace: vi.fn() }));
vi.mock("next/navigation", () => ({ useRouter: () => router }));

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const DONE = { has_profile: false, onboarding: { missing: [], awaiting_migration: false } };
const SAVE_ERROR = "Couldn't save your consent. Please try again.";

let requests: OnboardingRequest[];
beforeEach(() => {
  localStorage.clear();
  router.replace.mockClear();
  requests = [];
  bffAnswers(DONE);
});

function bffAnswers(body: object, status = 200) {
  server.use(
    http.post("/api/onboarding", async ({ request }) => {
      requests.push((await request.json()) as OnboardingRequest);
      return HttpResponse.json(body, { status });
    })
  );
}

function consentStatusIs(body: object, status = 200) {
  server.use(http.get(`/api/u/${USER_ID}/consent`, () => HttpResponse.json(body, { status })));
}

async function acceptConsent() {
  await userEvent.click(await screen.findByRole("checkbox"));
  await clickContinue();
}

async function clickContinue() {
  await userEvent.click(screen.getByRole("button", { name: "Continue" }));
}

function visitNew(query: string) {
  window.history.replaceState(null, "", `/new${query}`);
  return renderWithProviders(<NewUserPage />);
}

describe("/new", () => {
  it.each([
    ["?engine=agent", "agent"],
    ["?engine=scripted", "scripted"],
    ["?engine=nonsense", undefined],
    ["", undefined],
  ])("%s onboards a new User with the engine %s", async (query, engine) => {
    visitNew(query);
    await acceptConsent();

    const userId = getStoredUserId();
    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/u/${userId}/chat`));
    expect(requests).toHaveLength(1);
    expect(requests[0].user_id).toBe(userId);
    expect(requests[0].consent?.version).toBe("2026-09-17");
    expect(requests[0].engine).toBe(engine);
  });

  it("shows an error when a step fails, and Continue sends the same request again", async () => {
    bffAnswers({ detail: "Oops" }, 500);
    visitNew("?engine=agent");
    await acceptConsent();
    expect(await screen.findByText(SAVE_ERROR)).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();

    bffAnswers(DONE);
    await clickContinue();
    await waitFor(() => expect(router.replace).toHaveBeenCalled());
    expect(requests[1]).toEqual(requests[0]);
  });
});

describe("/", () => {
  it("sends someone who has consented to their chat, without the consent screen", async () => {
    setCurrentUserId(USER_ID);
    consentStatusIs({ consented: true, consented_at: "2026-12-19T09:00:00Z" });
    renderWithProviders(<Home />);

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/u/${USER_ID}/chat`));
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("onboards with the ids and engine of an abandoned /new", async () => {
    const abandoned = visitNew("?engine=agent");
    await screen.findByRole("checkbox");
    abandoned.unmount();
    const userId = getStoredUserId();
    server.use(
      http.get(`/api/u/${userId}/consent`, () =>
        HttpResponse.json({ consented: false, consented_at: null })
      )
    );

    renderWithProviders(<Home />);
    await acceptConsent();

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/u/${userId}/chat`));
    expect(requests[0]).toMatchObject({ user_id: userId, engine: "agent" });
    expect(requests[0].consent?.version).toBe("2026-09-17");
  });

  it("lets someone with only an old consent record through when it couldn't be read", async () => {
    setCurrentUserId(USER_ID);
    consentStatusIs({ detail: "Oops" }, 500);
    bffAnswers({ has_profile: true, onboarding: { missing: [], awaiting_migration: true } });
    renderWithProviders(<Home />);
    await acceptConsent();

    await waitFor(() => expect(router.replace).toHaveBeenCalledWith(`/u/${USER_ID}/chat`));
  });

  it("shows an error when a step fails", async () => {
    setCurrentUserId(USER_ID);
    consentStatusIs({ consented: false, consented_at: null });
    bffAnswers({ detail: "Oops" }, 500);
    renderWithProviders(<Home />);
    await acceptConsent();

    expect(await screen.findByText(SAVE_ERROR)).toBeInTheDocument();
    expect(router.replace).not.toHaveBeenCalled();
  });
});
