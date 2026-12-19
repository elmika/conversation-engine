/**
 * TypeScript interfaces mirroring the FastAPI Pydantic schemas and SSE wire shapes.
 * Keep in sync with app/api/schemas.py whenever the backend API changes.
 */

// ---------------------------------------------------------------------------
// Request types
// ---------------------------------------------------------------------------

export type MessageRole = "user" | "assistant" | "system";

export interface ConversationMessage {
  role: MessageRole;
  content: string;
}

export interface ConversationRequest {
  // No prompt_slug/model_slug — the learner-facing API doesn't accept them
  // (see backend ConversationRequest's docstring). Which prompt/model drives a
  // turn is a server-owned decision.
  messages: ConversationMessage[];
}

// ---------------------------------------------------------------------------
// Non-streaming response types
// ---------------------------------------------------------------------------

export interface ConversationResponse {
  // Deliberately no model/timings — platform-internal detail, not returned
  // to the learner-facing client (see backend ConversationResponse's
  // docstring). Still recorded server-side in the runs table regardless.
  conversation_id: string;
  assistant_message: string;
}

export interface ConversationSummary {
  id: string;
  name?: string | null;
  created_at: string; // ISO 8601
  last_activity?: string | null;
  first_message?: string | null;
  ended_at?: string | null; // ISO 8601; null/undefined means still active
  user_id?: string | null; // populated only by the admin cross-user listing
}

export interface ConversationListResponse {
  conversations: ConversationSummary[];
  total: number;
  page: number;
  page_size: number;
}

export interface Message {
  id: number;
  role: MessageRole;
  content: string;
  created_at: string; // ISO 8601
}

export interface MessagesResponse {
  conversation_id: string;
  ended_at?: string | null; // ISO 8601; null/undefined means still active
  prompt_slug?: string | null; // course/prompt locked in at conversation creation
  messages: Message[];
}

export interface Prompt {
  slug: string;
  name: string;
  system_prompt: string;
  model?: string | null;
  is_active: boolean;
}

export interface PromptCreateRequest {
  slug: string;
  name: string;
  system_prompt: string;
  model?: string | null;
}

export interface PromptUpdateRequest {
  name: string;
  system_prompt: string;
  model?: string | null;
}

export interface PromptsResponse {
  prompts: Prompt[];
}

export interface PromptRenderResponse {
  slug: string;
  name: string;
  rendered_prompt: string;
}

export interface ModelSchema {
  slug: string;
  name: string;
  description: string;
}

export interface ModelsResponse {
  models: ModelSchema[];
}

export interface UserUsage {
  user_id: string;
  usd_today: number;
}

export interface UsageTodayResponse {
  platform_usd_today: number;
  by_user: UserUsage[];
}

// ---------------------------------------------------------------------------
// SSE event data payloads
// ---------------------------------------------------------------------------

/** Payload of the first `meta` event on a streaming connection. */
export interface SSEMetaData {
  conversation_id: string;
  prompt_slug: string;
}

/** Payload of each `chunk` event — incremental text fragment. */
export interface SSEChunkData {
  delta: string;
}

/** Error object present on the `done` event when the stream ended in failure. */
export interface SSEErrorPayload {
  type: "http_error" | "internal_error";
  status_code?: number;
  message: string;
  conversation_id?: string; // present on 409 active-conversation errors
}

export interface ChecklistItem {
  title: string;
  done: boolean;
}

export interface SessionSummaryModule {
  title: string;
  status: "done" | "current" | "upcoming" | null;
  checklist: ChecklistItem[] | null;
}

export interface SessionSummary {
  course_name: string | null;
  modules: SessionSummaryModule[];
  next_step: string | null;
}

export interface EndSessionResponse {
  status: string;
  summary: SessionSummary | null;
}

export interface ConsentStatus {
  consented: boolean;
  consented_at: string | null;
}

export type TutorEngine = "scripted" | "agent";

export type OnboardingStep = "user" | "consent" | "learner" | "course";

/** Where a person is in onboarding. Without `onboarding`, nothing is missing. */
export interface UserStatus {
  has_profile: boolean;
  onboarding?: {
    missing: OnboardingStep[];
    awaiting_migration: boolean;
  };
  course?: {
    id: string;
    tutor_engine: TutorEngine;
    tutor_available: boolean;
  } | null;
}

/** Body of POST /api/onboarding. The browser makes the ids, so a retry sends the same ones. */
export interface OnboardingRequest {
  user_id: string;
  /** Only when the person just accepted the consent screen. */
  consent?: { id: string; version: string };
  course_id: string;
  engine?: TutorEngine;
}

/**
 * Payload of the terminal `done` event.
 * On success: conversation_id, assistant_message are present (no model/
 * timings — platform-internal detail, not returned to the learner-facing
 * client). On failure: only `error` is present.
 */
export interface SSEDoneData {
  conversation_id?: string;
  assistant_message?: string;
  error?: SSEErrorPayload;
}

// ---------------------------------------------------------------------------
// Discriminated union used by parseSSEStream
// ---------------------------------------------------------------------------

export interface MetaEvent {
  event: "meta";
  data: SSEMetaData;
}

export interface ChunkEvent {
  event: "chunk";
  data: SSEChunkData;
}

export interface DoneEvent {
  event: "done";
  data: SSEDoneData;
}

export type SSEEvent = MetaEvent | ChunkEvent | DoneEvent;

// ---------------------------------------------------------------------------
// API error
// ---------------------------------------------------------------------------

export interface ApiErrorBody {
  detail: string;
  request_id?: string;
}
