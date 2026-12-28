"use client";

/**
 * Force-starts a brand-new learner identity, discarding whatever UUID is
 * currently stored in this browser — for testing/demos where you want a
 * fresh learner without manually clearing localStorage.
 *
 * It is also the invite link: /new?engine=scripted|agent sets the Learner's
 * Default Tutor Engine. An engine we don't know is ignored.
 *
 * Unlike "/", this never reuses an existing stored UUID. Consent is always
 * unrecorded for a freshly-minted id, so this skips the consent-status
 * check "/" does and shows the consent screen directly. Once the freshly
 * minted id is stored, UserIdGate (app/u/[userId]/layout.tsx) trusts it
 * immediately on arrival at /u/{id}/chat — it matches what's already in
 * localStorage, so there's no existence check and no chance of landing on
 * the "not found" screen.
 */

import { useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { mintNewUserId } from "@/lib/user-id";
import { completeOnboarding, parseEngine, startOnboarding } from "@/lib/onboarding";
import { CONSENT_VERSION, ConsentScreen } from "@/components/ConsentScreen";

export default function NewUserPage() {
  const router = useRouter();
  const [userId, setUserId] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const id = mintNewUserId();
    const engine = new URLSearchParams(window.location.search).get("engine");
    startOnboarding(id, parseEngine(engine));
    setUserId(id);
  }, []);

  async function handleContinue() {
    if (!userId) return;
    setIsSubmitting(true);
    setError(null);
    try {
      await completeOnboarding(userId, CONSENT_VERSION);
      router.replace(`/u/${userId}/chat`);
    } catch {
      setError("Couldn't save your consent. Please try again.");
      setIsSubmitting(false);
    }
  }

  if (!userId) return null;

  return <ConsentScreen onContinue={handleContinue} isSubmitting={isSubmitting} error={error} />;
}
