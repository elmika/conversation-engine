import { useQuery, useQueryClient } from "@tanstack/react-query";
import { fetchUserStatus } from "@/lib/api-client";
import { completeOnboarding } from "@/lib/onboarding";
import type { UserStatus } from "@/lib/types";

/**
 * True when the missing steps can be completed without asking the person anything. A missing
 * User or Consent can't: the consent gate (403, then "/") handles those.
 */
function canBeCompleted(status: UserStatus | undefined): boolean {
  const missing = status?.onboarding?.missing ?? [];
  return missing.length > 0 && !missing.includes("user") && !missing.includes("consent");
}

/**
 * The user's status, with any missing onboarding steps completed when `complete` is set.
 *
 * Completing is a query, not a mutation, so that it runs once however often the component
 * mounts (React's strict mode mounts twice). Repeating it is safe: it sends the same ids.
 */
export function useOnboardedStatus(userId: string, { complete }: { complete: boolean }) {
  const queryClient = useQueryClient();
  const statusKey = ["user-status", userId];
  const { data: userStatus, isFetching: isCheckingStatus, refetch } = useQuery({
    queryKey: statusKey,
    queryFn: () => fetchUserStatus(userId),
    staleTime: 60_000,
  });

  const isIncomplete = canBeCompleted(userStatus);
  const completion = useQuery({
    queryKey: ["complete-onboarding", userId],
    queryFn: async () => {
      const completed = await completeOnboarding(userId);
      // A status read that started earlier must not overwrite the fresh one.
      await queryClient.cancelQueries({ queryKey: statusKey });
      queryClient.setQueryData(statusKey, completed);
      return completed;
    },
    enabled: complete && isIncomplete,
    staleTime: Infinity,
    retry: false,
    refetchOnWindowFocus: false,
  });

  return {
    userStatus,
    isCheckingStatus,
    checkStatus: () => void refetch(),
    isIncomplete,
    isCompleting: completion.isFetching,
    // Also when the call succeeded but a step is still missing: trying again is then up to them.
    completionFailed: complete && isIncomplete && completion.isFetched && !completion.isFetching,
    retryCompletion: () => void completion.refetch(),
  };
}
