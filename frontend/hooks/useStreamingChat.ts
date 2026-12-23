"use client";

import { useCallback, useRef, useState } from "react";
import { useQueryClient } from "@tanstack/react-query";
import {
  createConversationStream,
  appendConversationTurnStream,
  rewindConversationStream,
  initSessionStream,
  ApiError,
} from "@/lib/api-client";
import { parseSSEStream, untilDone } from "@/lib/stream-parser";
import type { ConversationRequest } from "@/lib/types";

// ---------------------------------------------------------------------------
// State machine types
// ---------------------------------------------------------------------------

export type StreamStatus = "idle" | "connecting" | "streaming" | "done" | "error";

export interface StreamingChatState {
  status: StreamStatus;
  /** Accumulated text during streaming; the final message on done. */
  partialText: string;
  /** Set when status === "done" (success path). */
  conversationId: string | null;
  /** Prompt slug driving this response, captured from the SSE meta event. */
  promptSlug: string | null;
  /** Set when status === "error". */
  errorMessage: string | null;
  /** HTTP status of the error, when it came from an ApiError (e.g. 403 from
   * require_consent, raised before the route body runs — never surfaced as
   * an SSE done-error event, only as a thrown ApiError). Lets callers branch
   * on specific status codes (see ChatShell's 403 → consent-gate redirect)
   * without string-matching errorMessage. */
  errorStatus: number | null;
}

const INITIAL_STATE: StreamingChatState = {
  status: "idle",
  partialText: "",
  conversationId: null,
  promptSlug: null,
  errorMessage: null,
  errorStatus: null,
};

// ---------------------------------------------------------------------------
// Hook
// ---------------------------------------------------------------------------

// eslint-disable-next-line max-lines-per-function -- #129
export function useStreamingChat(userId: string) {
  const queryClient = useQueryClient();
  const abortRef = useRef<AbortController | null>(null);
  const [state, setState] = useState<StreamingChatState>(INITIAL_STATE);

  // A reply that doesn't finish (Stop or an error) leaves the learner's message with ChatShell's
  // temporary id: refetch so the real ids replace it before an edit can rewind it (#64).
  const settle = useCallback(
    (patch: Partial<StreamingChatState>) => {
      setState((s) => ({ ...s, ...patch }));
      queryClient.invalidateQueries({ queryKey: ["messages", userId] });
    },
    [queryClient, userId]
  );

  const sendMessage = useCallback(
    // eslint-disable-next-line complexity -- #129
    async (body: ConversationRequest, existingConversationId?: string) => {
      // Cancel any in-progress request
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState({
        status: "connecting",
        partialText: "",
        conversationId: existingConversationId ?? null,
        promptSlug: null,
        errorMessage: null,
        errorStatus: null,
      });

      try {
        const stream = existingConversationId
          ? await appendConversationTurnStream(
              userId,
              existingConversationId,
              body,
              controller.signal
            )
          : await createConversationStream(userId, body, controller.signal);

        setState((s) => ({ ...s, status: "streaming" }));

        let finalConversationId = existingConversationId ?? null;
        let finalPromptSlug: string | null = null;
        let accText = "";

        for await (const event of untilDone(parseSSEStream(stream))) {
          if (controller.signal.aborted) break;

          if (event.event === "meta") {
            finalConversationId = event.data.conversation_id;
            finalPromptSlug = event.data.prompt_slug;
            setState((s) => ({ ...s, promptSlug: finalPromptSlug }));
          } else if (event.event === "chunk") {
            accText += event.data.delta;
            setState((s) => ({ ...s, partialText: accText }));
          } else if (event.event === "done") {
            if (event.data.error) {
              settle({
                status: "error",
                partialText: accText,
                conversationId: finalConversationId,
                promptSlug: finalPromptSlug,
                errorMessage: String(event.data.error.message ?? "Stream error"),
                errorStatus: event.data.error.status_code ?? null,
              });
              return;
            }
          }
        }

        if (controller.signal.aborted) return settle({ status: "idle" });

        setState({
          status: "done",
          partialText: accText,
          conversationId: finalConversationId,
          promptSlug: finalPromptSlug,
          errorMessage: null,
          errorStatus: null,
        });

        // Invalidate so history sidebar + message list reflect the new turn
        if (finalConversationId) {
          queryClient.invalidateQueries({
            queryKey: ["messages", userId, finalConversationId],
          });
        }
        if (!existingConversationId) {
          // New conversation created — refresh the list
          queryClient.invalidateQueries({ queryKey: ["conversations", userId] });
        }
      } catch (err) {
        if (controller.signal.aborted) return settle({ status: "idle" });
        const message =
          err instanceof Error ? err.message : "An unexpected error occurred.";
        const status = err instanceof ApiError ? err.status : null;
        settle({ status: "error", errorMessage: message, errorStatus: status });
      }
    },
    [queryClient, userId, settle]
  );

  const rewindAndStream = useCallback(
    async (
      conversationId: string,
      messageId: number,
      newContent: string,
      promptSlug?: string | null
      // eslint-disable-next-line complexity -- #129
    ) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState({
        status: "connecting",
        partialText: "",
        conversationId,
        promptSlug: null,
        errorMessage: null,
        errorStatus: null,
      });

      try {
        const stream = await rewindConversationStream(
          userId,
          conversationId,
          messageId,
          newContent,
          promptSlug,
          controller.signal
        );

        setState((s) => ({ ...s, status: "streaming" }));
        let finalPromptSlug: string | null = null;
        let accText = "";

        for await (const event of untilDone(parseSSEStream(stream))) {
          if (controller.signal.aborted) break;

          if (event.event === "meta") {
            finalPromptSlug = event.data.prompt_slug;
            setState((s) => ({ ...s, promptSlug: finalPromptSlug }));
          } else if (event.event === "chunk") {
            accText += event.data.delta;
            setState((s) => ({ ...s, partialText: accText }));
          } else if (event.event === "done") {
            if (event.data.error) {
              settle({
                status: "error",
                partialText: accText,
                conversationId,
                promptSlug: finalPromptSlug,
                errorMessage: String(event.data.error.message ?? "Stream error"),
                errorStatus: event.data.error.status_code ?? null,
              });
              return;
            }
          }
        }

        if (controller.signal.aborted) return settle({ status: "idle" });

        setState({
          status: "done",
          partialText: accText,
          conversationId,
          promptSlug: finalPromptSlug,
          errorMessage: null,
          errorStatus: null,
        });

        queryClient.invalidateQueries({ queryKey: ["messages", userId, conversationId] });
      } catch (err) {
        if (controller.signal.aborted) return settle({ status: "idle" });
        const message =
          err instanceof Error ? err.message : "An unexpected error occurred.";
        const status = err instanceof ApiError ? err.status : null;
        settle({ status: "error", errorMessage: message, errorStatus: status });
      }
    },
    [queryClient, userId, settle]
  );

  const initSession = useCallback(
    async (
      promptSlug?: string | null,
      modelSlug?: string | null,
      onActiveConversation?: (conversationId: string) => void,
      // eslint-disable-next-line complexity -- #129
    ) => {
      abortRef.current?.abort();
      const controller = new AbortController();
      abortRef.current = controller;

      setState({
        status: "connecting",
        partialText: "",
        conversationId: null,
        promptSlug: null,
        errorMessage: null,
        errorStatus: null,
      });

      try {
        const stream = await initSessionStream(
          userId,
          { prompt_slug: promptSlug, model_slug: modelSlug },
          controller.signal
        );

        setState((s) => ({ ...s, status: "streaming" }));

        let finalConversationId: string | null = null;
        let finalPromptSlug: string | null = null;
        let accText = "";
        let notifiedActiveConversation = false;

        for await (const event of untilDone(parseSSEStream(stream))) {
          if (controller.signal.aborted) break;

          if (event.event === "meta") {
            finalConversationId = event.data.conversation_id;
            finalPromptSlug = event.data.prompt_slug;
            setState((s) => ({ ...s, promptSlug: finalPromptSlug }));
            if (finalConversationId && onActiveConversation && !notifiedActiveConversation) {
              notifiedActiveConversation = true;
              onActiveConversation(finalConversationId);
            }
          } else if (event.event === "chunk") {
            accText += event.data.delta;
            setState((s) => ({ ...s, partialText: accText }));
          } else if (event.event === "done") {
            if (event.data.error) {
              // eslint-disable-next-line max-depth -- #129
              if (event.data.error.status_code === 409 && onActiveConversation) {
                const activeId = event.data.error.conversation_id;
                // eslint-disable-next-line max-depth -- #129
                if (activeId) {
                  setState(INITIAL_STATE);
                  onActiveConversation(String(activeId));
                  return;
                }
              }
              settle({
                status: "error",
                partialText: accText,
                conversationId: finalConversationId,
                promptSlug: finalPromptSlug,
                errorMessage: String(event.data.error.message ?? "Failed to open session"),
                errorStatus: event.data.error.status_code ?? null,
              });
              return;
            }
          }
        }

        if (controller.signal.aborted) return settle({ status: "idle" });

        setState({
          status: "done",
          partialText: accText,
          conversationId: finalConversationId,
          promptSlug: finalPromptSlug,
          errorMessage: null,
          errorStatus: null,
        });

        if (finalConversationId) {
          queryClient.invalidateQueries({ queryKey: ["messages", userId, finalConversationId] });
          queryClient.invalidateQueries({ queryKey: ["conversations", userId] });
        }
      } catch (err) {
        if (controller.signal.aborted) return settle({ status: "idle" });
        // 409: an active session already exists — navigate to it instead of showing an error
        if (err instanceof ApiError && err.status === 409 && onActiveConversation) {
          const activeId = (err.detail as { conversation_id?: string } | null)?.conversation_id;
          if (activeId) {
            setState(INITIAL_STATE);
            onActiveConversation(activeId);
            return;
          }
        }
        const message = err instanceof Error ? err.message : "An unexpected error occurred.";
        const status = err instanceof ApiError ? err.status : null;
        settle({ status: "error", errorMessage: message, errorStatus: status });
      }
    },
    [queryClient, userId, settle]
  );

  const cancel = useCallback(() => {
    abortRef.current?.abort();
  }, []);

  const reset = useCallback(() => {
    abortRef.current?.abort();
    setState(INITIAL_STATE);
  }, []);

  return { ...state, sendMessage, initSession, rewindAndStream, cancel, reset };
}
