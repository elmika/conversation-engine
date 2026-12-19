// @vitest-environment node
import { beforeEach, describe, expect, it } from "vitest";
import { http, HttpResponse } from "msw";
import { NextRequest } from "next/server";
import { POST } from "@/app/api/u/[userId]/consent/route";
import { FASTAPI_URL } from "@/lib/bff";
import { server } from "../mocks/server";

const USER_ID = "3f2b8c1e-9d4a-4c6b-8e2f-1a2b3c4d5e6f";
const USER = { id: USER_ID, created_at: "2026-12-19T09:00:00Z" };
const CONSENT = {
  id: "c1111111-1111-4111-8111-111111111111",
  consent_version: "2026-09-17",
  accepted_at: "2026-12-19T09:00:01Z",
};
const UUID_V4 = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;

interface Answer {
  status: number;
  body: object;
}

function refusal(status: number, code: string, extra: object = {}): Answer {
  return { status, body: { detail: { code, message: "Refused", ...extra } } };
}

const CREATED_USER = { status: 201, body: USER };
const CREATED_CONSENT = { status: 201, body: CONSENT };

let calls: { path: string; body: Record<string, string> }[];
beforeEach(() => {
  calls = [];
});

/** What the API answers to each call. The calls it gets are kept in `calls`. */
function apiAnswers(user: Answer, consent: Answer) {
  const answerWith =
    ({ status, body }: Answer) =>
    async ({ request }: { request: Request }) => {
      const sent = (await request.json()) as Record<string, string>;
      calls.push({ path: new URL(request.url).pathname, body: sent });
      return HttpResponse.json(body, { status });
    };
  server.use(
    http.post(`${FASTAPI_URL}/users`, answerWith(user)),
    http.post(`${FASTAPI_URL}/u/${USER_ID}/consent`, answerWith(consent))
  );
}

function postConsent() {
  const request = new NextRequest(`http://localhost:3000/api/u/${USER_ID}/consent`, {
    method: "POST",
  });
  return POST(request, { params: Promise.resolve({ userId: USER_ID }) });
}

describe("POST /api/u/[userId]/consent", () => {
  it("creates the User, then records their Consent", async () => {
    apiAnswers(CREATED_USER, CREATED_CONSENT);
    const res = await postConsent();

    expect(res.ok).toBe(true);
    expect(calls).toEqual([
      { path: "/users", body: { id: USER_ID } },
      {
        path: `/u/${USER_ID}/consent`,
        body: { id: expect.stringMatching(UUID_V4), consent_version: "2026-09-17" },
      },
    ]);
  });

  it("counts a User and a Consent that already exist as done", async () => {
    apiAnswers(
      refusal(409, "already_exists", { existing: USER }),
      refusal(409, "already_exists", { existing: CONSENT })
    );
    const res = await postConsent();

    expect(res.ok).toBe(true);
    expect(calls).toHaveLength(2);
  });

  it("counts a Consent from before versions as done", async () => {
    apiAnswers(
      refusal(409, "already_exists", { existing: USER }),
      refusal(409, "consent_predates_versioning")
    );
    expect((await postConsent()).ok).toBe(true);
  });

  it("reports a Consent id that is someone else's as an error", async () => {
    apiAnswers(CREATED_USER, refusal(409, "already_exists", { existing: null }));
    expect((await postConsent()).status).toBe(409);
  });

  it("stops when the User can't be created", async () => {
    apiAnswers(refusal(422, "invalid_id"), CREATED_CONSENT);
    const res = await postConsent();

    expect(res.status).toBe(422);
    expect(calls).toHaveLength(1);
  });
});
