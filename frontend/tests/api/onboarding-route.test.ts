// @vitest-environment node
import { beforeEach, describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { NextRequest } from "next/server";
import { POST } from "@/app/api/onboarding/route";
import { FASTAPI_URL } from "@/lib/bff";
import { server } from "../mocks/server";

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const CONSENT_ID = "c1111111-1111-4111-8111-111111111111";
const COURSE_ID = "d2222222-2222-4222-8222-222222222222";
const AT = "2026-12-19T09:00:00Z";

const USER = { id: USER_ID, created_at: AT };
const CONSENT = { id: CONSENT_ID, consent_version: "2026-09-17", accepted_at: AT };
const LEARNER = { id: USER_ID, default_tutor_engine: "agent", created_at: AT };
const COURSE = { id: COURSE_ID, tutor_engine: "agent", created_at: AT };

const USER_PATH = "/users";
const CONSENT_PATH = `/u/${USER_ID}/consent`;
const LEARNER_PATH = "/learners";
const COURSE_PATH = `/learners/${USER_ID}/courses`;

const REQUEST = {
  user_id: USER_ID,
  consent: { id: CONSENT_ID, version: "2026-09-17" },
  course_id: COURSE_ID,
  engine: "agent",
};

const DONE = {
  has_profile: false,
  onboarding: { missing: [], awaiting_migration: false },
  course: { id: COURSE_ID, tutor_engine: "agent", tutor_available: false },
};

function statusMissing(...missing: string[]) {
  return { has_profile: false, onboarding: { missing, awaiting_migration: false }, course: null };
}

interface Answer {
  status: number;
  body: object;
}

function refusal(status: number, code: string, extra: object = {}): Answer {
  return { status, body: { detail: { code, message: "Refused", ...extra } } };
}

let posts: { path: string; body: Record<string, string> }[];
beforeEach(() => {
  posts = [];
});

/**
 * The API: each status in turn (the last one repeats), and a 201 for each creation unless
 * `refusals` has another answer for its path. The creations it gets are kept in `posts`.
 */
function apiAnswers(statuses: object[], refusals: Record<string, Answer> = {}) {
  const left = [...statuses];
  const created: [string, object][] = [
    [USER_PATH, USER],
    [CONSENT_PATH, CONSENT],
    [LEARNER_PATH, LEARNER],
    [COURSE_PATH, COURSE],
  ];
  server.use(
    http.get(`${FASTAPI_URL}/u/${USER_ID}/status`, () =>
      HttpResponse.json(left.length > 1 ? left.shift() : left[0])
    ),
    ...created.map(([path, entity]) =>
      http.post(`${FASTAPI_URL}${path}`, async ({ request }) => {
        posts.push({ path, body: (await request.json()) as Record<string, string> });
        const { status, body } = refusals[path] ?? { status: 201, body: entity };
        return HttpResponse.json(body, { status });
      })
    )
  );
}

function postOnboarding(body: object = REQUEST) {
  return POST(
    new NextRequest("http://localhost:3000/api/onboarding", {
      method: "POST",
      body: JSON.stringify(body),
    })
  );
}

const postedPaths = () => posts.map((post) => post.path);

describe("POST /api/onboarding", () => {
  it("creates the User, Consent, Learner and Course, and answers with the fresh status", async () => {
    apiAnswers([statusMissing("user", "consent", "learner", "course"), DONE]);
    const res = await postOnboarding();

    expect(res.status).toBe(200);
    expect(await res.json()).toEqual(DONE);
    expect(posts).toEqual([
      { path: USER_PATH, body: { id: USER_ID } },
      { path: CONSENT_PATH, body: { id: CONSENT_ID, consent_version: "2026-09-17" } },
      { path: LEARNER_PATH, body: { id: USER_ID, default_tutor_engine: "agent" } },
      // No engine: the Course takes its Learner's default.
      { path: COURSE_PATH, body: { id: COURSE_ID } },
    ]);
  });

  it.each([
    [["consent", "learner", "course"], [CONSENT_PATH, LEARNER_PATH, COURSE_PATH]],
    [["learner", "course"], [LEARNER_PATH, COURSE_PATH]],
    [["course"], [COURSE_PATH]],
  ])("resumes when %j is missing", async (missing, paths) => {
    apiAnswers([statusMissing(...missing), DONE]);
    const res = await postOnboarding();

    expect(await res.json()).toEqual(DONE);
    expect(postedPaths()).toEqual(paths);
  });

  it("counts entities that already exist as done, so a double tap is harmless", async () => {
    const existing = (entity: object) => refusal(409, "already_exists", { existing: entity });
    apiAnswers([statusMissing("user", "consent", "learner", "course"), DONE], {
      [USER_PATH]: existing(USER),
      [CONSENT_PATH]: existing(CONSENT),
      [LEARNER_PATH]: existing(LEARNER),
      [COURSE_PATH]: existing(COURSE),
    });
    const res = await postOnboarding();

    expect(res.status).toBe(200);
    expect(await res.json()).toEqual(DONE);
    expect(posts).toHaveLength(4);
  });

  it.each([
    ["a User the API refuses", USER_PATH, refusal(422, "invalid_id"), 1],
    ["a Consent the API fails on", CONSENT_PATH, { status: 500, body: { detail: "Oops" } }, 2],
    ["a Learner without Consent", LEARNER_PATH, refusal(403, "consent_required"), 3],
    ["a Course id that is someone else's", COURSE_PATH, refusal(409, "already_exists", { existing: null }), 4],
    ["a 409 that has no existing", CONSENT_PATH, refusal(409, "consent_predates_versioning"), 2],
  ])("stops at %s and passes the error on", async (_case, path, answer, postCount) => {
    apiAnswers([statusMissing("user", "consent", "learner", "course")], { [path]: answer });
    const res = await postOnboarding();

    expect(res.status).toBe(answer.status);
    expect(await res.json()).toEqual(answer.body);
    expect(posts).toHaveLength(postCount);
  });

  it("passes on a status it can't read, and posts nothing", async () => {
    server.use(
      http.get(`${FASTAPI_URL}/u/${USER_ID}/status`, () =>
        HttpResponse.json({ detail: "Oops" }, { status: 500 })
      )
    );
    const res = await postOnboarding();

    expect(res.status).toBe(500);
    expect(await res.json()).toEqual({ detail: "Oops" });
  });

  it.each([[["user", "consent", "learner", "course"]], [["consent", "learner", "course"]]])(
    "posts nothing when %j is missing and the request has no Consent",
    async (missing) => {
      const status = statusMissing(...missing);
      apiAnswers([status]);
      const res = await postOnboarding({ user_id: USER_ID, course_id: COURSE_ID });

      expect(res.status).toBe(200);
      expect(await res.json()).toEqual(status);
      expect(posts).toEqual([]);
    }
  );

  it("completes a returning learner's Learner and Course without a Consent in the request", async () => {
    apiAnswers([statusMissing("learner", "course"), DONE]);
    await postOnboarding({ user_id: USER_ID, course_id: COURSE_ID });

    expect(posts).toEqual([
      { path: LEARNER_PATH, body: { id: USER_ID } },
      { path: COURSE_PATH, body: { id: COURSE_ID } },
    ]);
  });

  it("posts nothing for someone awaiting migration, even from the consent screen", async () => {
    const awaiting = {
      has_profile: true,
      onboarding: { missing: [], awaiting_migration: true },
      course: null,
    };
    apiAnswers([awaiting]);
    const res = await postOnboarding();

    expect(await res.json()).toEqual(awaiting);
    expect(posts).toEqual([]);
  });

  it("drops an engine it doesn't know", async () => {
    apiAnswers([statusMissing("learner", "course"), DONE]);
    await postOnboarding({ ...REQUEST, engine: "nonsense" });

    expect(posts[0]).toEqual({ path: LEARNER_PATH, body: { id: USER_ID } });
  });
});
