import { beforeEach, describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { completeOnboarding, parseEngine, startOnboarding } from "@/lib/onboarding";
import type { OnboardingRequest } from "@/lib/types";
import { server } from "../mocks/server";

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const OTHER_USER_ID = "4a3c9d2f-0e5b-4d7c-9f3a-2b3c4d5e6f70";
const VERSION = "2026-09-17";
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

const DONE = { has_profile: false, onboarding: { missing: [], awaiting_migration: false } };
const UNFINISHED = {
  has_profile: false,
  onboarding: { missing: ["learner", "course"], awaiting_migration: false },
};

let requests: OnboardingRequest[];
beforeEach(() => {
  localStorage.clear();
  requests = [];
});

function bffAnswers(body: object, status = 200) {
  server.use(
    http.post("/api/onboarding", async ({ request }) => {
      requests.push((await request.json()) as OnboardingRequest);
      return HttpResponse.json(body, { status });
    })
  );
}

describe("parseEngine", () => {
  it("keeps the engines an invite link can name", () => {
    expect(parseEngine("scripted")).toBe("scripted");
    expect(parseEngine("agent")).toBe("agent");
  });

  it.each(["nonsense", "Agent", "", null, undefined, 1, "toString"])("drops %j", (value) => {
    expect(parseEngine(value)).toBeUndefined();
  });
});

describe("completeOnboarding", () => {
  it("sends new ids, the accepted consent version and the engine, and returns the status", async () => {
    bffAnswers(DONE);
    startOnboarding(USER_ID, "agent");

    expect(await completeOnboarding(USER_ID, VERSION)).toEqual(DONE);
    expect(requests).toEqual([
      {
        user_id: USER_ID,
        consent: { id: expect.stringMatching(UUID_V4), version: VERSION },
        course_id: expect.stringMatching(UUID_V4),
        engine: "agent",
      },
    ]);
  });

  it("sends no Consent unless a version was just accepted", async () => {
    bffAnswers(DONE);
    await completeOnboarding(USER_ID);

    expect(requests[0]).not.toHaveProperty("consent");
  });

  it("sends the same ids and engine again after a failure", async () => {
    startOnboarding(USER_ID, "agent");
    bffAnswers({ detail: "Oops" }, 500);
    await expect(completeOnboarding(USER_ID, VERSION)).rejects.toThrow();
    bffAnswers(DONE);
    await completeOnboarding(USER_ID, VERSION);

    expect(requests).toHaveLength(2);
    expect(requests[1]).toEqual(requests[0]);
  });

  it("keeps the ids it made itself for a retry, and sends no engine", async () => {
    bffAnswers(UNFINISHED);
    await completeOnboarding(USER_ID);
    await completeOnboarding(USER_ID);

    expect(requests[0]).toEqual({
      user_id: USER_ID,
      course_id: expect.stringMatching(UUID_V4),
    });
    expect(requests[1]).toEqual(requests[0]);
  });

  it("forgets the ids and the engine once nothing is missing", async () => {
    bffAnswers(DONE);
    startOnboarding(USER_ID, "agent");
    await completeOnboarding(USER_ID, VERSION);
    expect(localStorage).toHaveLength(0);
  });

  it("ignores what is stored for another User", async () => {
    bffAnswers(UNFINISHED);
    startOnboarding(OTHER_USER_ID, "agent");
    await completeOnboarding(OTHER_USER_ID, VERSION);
    await completeOnboarding(USER_ID, VERSION);

    const [others, own] = requests;
    expect(own.user_id).toBe(USER_ID);
    expect(own.engine).toBeUndefined();
    expect(own.course_id).not.toBe(others.course_id);
    expect(own.consent?.id).not.toBe(others.consent?.id);
  });

  it("starts over when what is stored can't be read", async () => {
    bffAnswers(UNFINISHED);
    await completeOnboarding(USER_ID);
    for (const key of Object.keys(localStorage)) localStorage.setItem(key, "{not json");
    await completeOnboarding(USER_ID);

    expect(requests[1].course_id).toMatch(UUID_V4);
  });
});
