import { NextRequest, NextResponse } from "next/server";
import { proxyJson } from "@/lib/bff";

interface Params {
  params: Promise<{ userId: string }>;
}

/** The version of the consent screen that a learner accepts (components/ConsentScreen.tsx). */
const CONSENT_VERSION = "2026-09-17";

/** GET /api/u/[userId]/consent — check whether this learner has consented */
export async function GET(_request: NextRequest, { params }: Params) {
  const { userId } = await params;
  return proxyJson(`/u/${userId}/consent`);
}

/**
 * POST /api/u/[userId]/consent — create this learner's User, then record their Consent.
 *
 * Answers 204 when both are there, whether or not this call made them, so a double click or a
 * retry is harmless. Any other answer is the API's refusal, passed on.
 */
export async function POST(_request: NextRequest, { params }: Params) {
  const { userId } = await params;

  const user = await create("/users", { id: userId });
  if (!(await isDone(user))) return user;

  const consent = await create(`/u/${userId}/consent`, {
    id: crypto.randomUUID(),
    consent_version: CONSENT_VERSION,
  });
  if (!(await isDone(consent))) return consent;

  return new NextResponse(null, { status: 204 });
}

function create(path: string, entity: object): Promise<NextResponse> {
  return proxyJson(path, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(entity),
  });
}

/** Whether the entity is there now: just created, or refused because the learner already has it. */
async function isDone(res: NextResponse): Promise<boolean> {
  if (res.ok) return true;
  if (res.status !== 409) return false;
  const { detail } = await res.clone().json();
  // Without an `existing`, the id is someone else's. The exception is a learner who consented
  // before consent screens had versions: they have consented, and the API lets them in.
  return Boolean(detail.existing) || detail.code === "consent_predates_versioning";
}
