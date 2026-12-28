import type { StreamStatus } from "@/hooks/useStreamingChat";
import { CUT_OFF_MESSAGE } from "@/lib/stream-parser";
import type { Message } from "@/lib/types";

interface StreamErrorBannerProps {
  status: StreamStatus;
  errorMessage: string | null;
  errorStatus: number | null;
  messages: Message[];
}

/**
 * The error banner for a reply that failed.
 *
 * Suppressed for 403 (consent required): that state is transient, immediately redirecting to "/"
 * (see ChatShell), so flashing the raw error first would be a jarring blip rather than a clean
 * handoff to the consent screen.
 *
 * A cut-off reply (#66) may still have been saved by the server: once the refetched list has a
 * reply after the learner's message, the banner goes away.
 */
export function StreamErrorBanner({ status, errorMessage, errorStatus, messages }: StreamErrorBannerProps) {
  if (status !== "error" || !errorMessage || errorStatus === 403) return null;
  const answered = messages[messages.length - 1]?.role === "assistant";
  if (errorMessage === CUT_OFF_MESSAGE && answered) return null;
  return (
    <div className="mx-4 mb-2 rounded-md border border-destructive/50 bg-destructive/10 px-3 py-2 text-sm text-destructive">
      {errorMessage}
    </div>
  );
}
