/**
 * Onboarding: User, Consent, Learner, Course.
 *
 * The browser makes the ids and keeps them, with the invite link's engine, until nothing is
 * missing. A retry or a later visit then sends the same ones, so nothing is created twice.
 *
 * The BFF imports this too, so localStorage is only touched inside functions.
 */

import { postOnboarding } from "./api-client";
import type { OnboardingStep, TutorEngine, UserStatus } from "./types";

const PENDING_KEY = "learning-platform-onboarding";

const TUTOR_ENGINES: readonly unknown[] = ["scripted", "agent"] satisfies TutorEngine[];

/** What is kept until onboarding is done. The Learner shares the User's id. */
interface PendingOnboarding {
  userId: string;
  consentId: string;
  courseId: string;
  engine?: TutorEngine;
}

/** The Tutor Engine that an invite link names, or undefined if it names none we know. */
export function parseEngine(value: unknown): TutorEngine | undefined {
  return TUTOR_ENGINES.includes(value) ? (value as TutorEngine) : undefined;
}

/** Make and keep the ids for this User's onboarding, replacing any that were kept before. */
export function startOnboarding(userId: string, engine?: TutorEngine): PendingOnboarding {
  const pending = {
    userId,
    consentId: crypto.randomUUID(),
    courseId: crypto.randomUUID(),
    engine,
  };
  localStorage.setItem(PENDING_KEY, JSON.stringify(pending));
  return pending;
}

/**
 * Create whatever this User's onboarding is missing, and return their fresh status.
 *
 * Pass `acceptedConsentVersion` only from a consent screen the person just accepted. Without
 * it, someone who hasn't consented gets nothing created, and their status says what is missing.
 */
export async function completeOnboarding(
  userId: string,
  acceptedConsentVersion?: string
): Promise<UserStatus> {
  const pending = readPending(userId) ?? startOnboarding(userId);
  const status = await postOnboarding({
    user_id: userId,
    consent: acceptedConsentVersion
      ? { id: pending.consentId, version: acceptedConsentVersion }
      : undefined,
    course_id: pending.courseId,
    engine: pending.engine,
  });
  if (!status.onboarding?.missing.length) localStorage.removeItem(PENDING_KEY);
  return status;
}

/**
 * Whether what is missing needs the person: only they can accept the consent screen, so a
 * missing User or Consent is never created without them.
 */
export function needsPerson(missing: OnboardingStep[]): boolean {
  return missing.includes("user") || missing.includes("consent");
}

/** What is kept for this User, or null if there is nothing, or it is someone else's. */
function readPending(userId: string): PendingOnboarding | null {
  try {
    const pending = JSON.parse(localStorage.getItem(PENDING_KEY) ?? "null");
    return pending?.userId === userId ? pending : null;
  } catch {
    return null;
  }
}
