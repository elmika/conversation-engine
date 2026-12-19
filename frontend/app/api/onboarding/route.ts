import { NextRequest, NextResponse } from "next/server";
import { proxyJson } from "@/lib/bff";
import { parseEngine } from "@/lib/onboarding";
import type { OnboardingRequest, OnboardingStep, UserStatus } from "@/lib/types";

/**
 * POST /api/onboarding — create what this person's onboarding is missing, then answer with
 * their fresh status.
 *
 * Answers 200 whether or not this call created anything, so a double click or a retry is
 * harmless. Any other answer is the API's refusal, passed on, and the steps after it weren't tried.
 */
export async function POST(request: NextRequest) {
  const onboarding: OnboardingRequest = await request.json();
  const statusPath = `/u/${encodeURIComponent(onboarding.user_id)}/status`;

  const current = await proxyJson(statusPath);
  if (!current.ok) return current;
  const status: UserStatus = await current.clone().json();
  const missing = status.onboarding?.missing ?? [];

  // Only a person on the consent screen can give a Consent: a returning visit never records one.
  const needsConsent = missing.includes("user") || missing.includes("consent");
  if (missing.length === 0 || (needsConsent && !onboarding.consent)) return current;

  for (const step of missing) {
    const res = await create(step, onboarding);
    if (!(await isDone(res))) return res;
  }
  return proxyJson(statusPath);
}

function create(step: OnboardingStep, onboarding: OnboardingRequest): Promise<NextResponse> {
  const { user_id, consent, course_id, engine } = onboarding;
  const userPath = encodeURIComponent(user_id);
  switch (step) {
    case "user":
      return post("/users", { id: user_id });
    case "consent":
      return post(`/u/${userPath}/consent`, {
        id: consent?.id,
        consent_version: consent?.version,
      });
    case "learner":
      return post("/learners", { id: user_id, default_tutor_engine: parseEngine(engine) });
    case "course":
      // No engine: the Course takes its Learner's default.
      return post(`/learners/${userPath}/courses`, { id: course_id });
  }
}

function post(path: string, entity: object): Promise<NextResponse> {
  return proxyJson(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(entity),
  });
}

/** Whether the entity is there now: just created, or refused because this person already has it. */
async function isDone(res: NextResponse): Promise<boolean> {
  if (res.ok) return true;
  if (res.status !== 409) return false;
  const { detail } = await res.clone().json();
  // Without an `existing`, the id is someone else's.
  return Boolean(detail.existing);
}
