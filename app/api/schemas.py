"""Request/response schemas for conversation API."""

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, Field

from app.learning.domain.learner import TutorEngine


class ConversationMessage(BaseModel):
    """Single message in a conversation turn."""

    role: str = Field(..., pattern="^(user|assistant|system)$")
    content: str


class ConversationRequest(BaseModel):
    """Request body for creating or extending a conversation (learner-facing).

    No prompt_slug/model_slug here on purpose — which prompt drives a turn and
    which model answers it are code-owned decisions (see CLAUDE.md "Layer
    model" / the lesson & setup flow orchestrators), never learner input.
    Admin/test tooling that needs to override either uses the mirrored
    Admin* request models on the /admin/u/{user_id}/... routes instead.
    """

    messages: list[ConversationMessage] = Field(..., min_length=1)


class InitSessionRequest(BaseModel):
    """Request body for AI-initiated session opening (learner-facing).

    Empty on purpose: which flow opens (setup vs. course session) is derived
    server-side from the learner's profile state, never client input. See
    ConversationRequest's docstring.
    """


class AdminConversationRequest(BaseModel):
    """Request body for creating/extending a conversation via /admin/u/{user_id}/...

    Unlike ConversationRequest, this legitimately accepts prompt_slug/model_slug
    overrides — used by internal test/comparison tooling (e.g.
    scripts/compare_outline_models.py) that needs to drive a specific prompt or
    model through the real flow. Gated by require_admin at the route level.
    """

    prompt_slug: Optional[str] = None
    model_slug: Optional[str] = None
    messages: list[ConversationMessage] = Field(..., min_length=1)


class AdminInitSessionRequest(BaseModel):
    """Request body for AI-initiated session opening via /admin/u/{user_id}/...

    See AdminConversationRequest's docstring.
    """

    prompt_slug: Optional[str] = None
    model_slug: Optional[str] = None


class TimingsSchema(BaseModel):
    """TTFB and total latency in ms."""

    ttfb_ms: int
    total_ms: int


class ConversationResponse(BaseModel):
    """Response envelope for a conversation turn.

    Deliberately excludes model/timing info — that's platform-internal detail,
    not something to leak to a learner-facing endpoint. It's still recorded
    server-side in the `runs` table regardless (see
    ConversationService.persist_stream_result); this just isn't returned over
    the wire to the client. See AdminConversationResponse for the variant that
    includes it, used only by admin/internal-tooling routes.
    """

    conversation_id: str
    assistant_message: str


class AdminConversationResponse(ConversationResponse):
    """Admin-only variant of ConversationResponse: includes model + timing
    info for internal comparison/QA tooling (e.g.
    scripts/compare_outline_models.py)."""

    model: str
    timings: TimingsSchema


class ConversationSummary(BaseModel):
    id: str
    name: Optional[str] = None
    created_at: str  # ISO 8601
    last_activity: Optional[str] = None
    first_message: Optional[str] = None
    ended_at: Optional[str] = None  # ISO 8601; None means still active
    user_id: Optional[str] = None  # populated only by admin cross-user listing


class ConversationRenameRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=256)


class ConversationRewindRequest(BaseModel):
    """No prompt_slug/model_slug — see ConversationRequest's docstring."""

    message_id: int
    content: str = Field(..., min_length=1)


class ConversationListResponse(BaseModel):
    conversations: list[ConversationSummary]
    total: int
    page: int
    page_size: int


class MessageSchema(BaseModel):
    id: int
    role: str
    content: str
    created_at: str


class MessagesResponse(BaseModel):
    conversation_id: str
    ended_at: Optional[str] = None  # ISO 8601; None means still active
    prompt_slug: Optional[str] = None  # course/prompt locked in at conversation creation
    messages: list[MessageSchema]


class ChecklistItemSchema(BaseModel):
    title: str
    done: bool


class SessionSummaryModuleSchema(BaseModel):
    title: str
    status: Optional[Literal["done", "current", "upcoming"]] = None
    checklist: Optional[list[ChecklistItemSchema]] = None


class SessionSummarySchema(BaseModel):
    course_name: Optional[str] = None
    modules: list[SessionSummaryModuleSchema] = []
    next_step: Optional[str] = None


class EndSessionResponse(BaseModel):
    status: str = "ended"
    summary: Optional[SessionSummarySchema] = None


class CompleteSetupResponse(BaseModel):
    status: str = "completed"


class UserCreateRequest(BaseModel):
    id: str


class UserResponse(BaseModel):
    id: str
    created_at: datetime


class ConsentStatusResponse(BaseModel):
    consented: bool
    consented_at: Optional[datetime] = None


class ConsentCreateRequest(BaseModel):
    id: str
    consent_version: str = Field(..., min_length=1)


class ConsentResponse(BaseModel):
    id: str
    consent_version: str
    accepted_at: datetime


class LearnerCreateRequest(BaseModel):
    id: str
    default_tutor_engine: Optional[TutorEngine] = None


class LearnerResponse(BaseModel):
    id: str
    default_tutor_engine: TutorEngine
    created_at: datetime


class CourseCreateRequest(BaseModel):
    id: str
    tutor_engine: Optional[TutorEngine] = None


class CourseResponse(BaseModel):
    id: str
    tutor_engine: TutorEngine
    created_at: datetime


class OnboardingStateSchema(BaseModel):
    """The onboarding steps still to do, in order: "user", "consent", "learner", "course"."""

    missing: list[str]
    awaiting_migration: bool


class CourseStatusSchema(BaseModel):
    id: str
    tutor_engine: TutorEngine
    tutor_available: bool


class UserStatusResponse(BaseModel):
    has_profile: bool
    onboarding: OnboardingStateSchema
    course: Optional[CourseStatusSchema] = None


class PromptSchema(BaseModel):
    slug: str
    name: str
    system_prompt: str
    model: Optional[str] = None
    is_active: bool = True


class PromptCreateRequest(BaseModel):
    slug: str = Field(..., pattern=r"^[a-z0-9][a-z0-9\-_]*$", max_length=128)
    name: str = Field(..., min_length=1, max_length=256)
    system_prompt: str = Field(..., min_length=1)
    model: Optional[str] = None


class PromptUpdateRequest(BaseModel):
    name: str = Field(..., min_length=1, max_length=256)
    system_prompt: str = Field(..., min_length=1)
    model: Optional[str] = None


class PromptsResponse(BaseModel):
    prompts: list[PromptSchema]


class ModelSchema(BaseModel):
    slug: str
    name: str
    description: str


class ModelsResponse(BaseModel):
    models: list[ModelSchema]


class PromptRenderResponse(BaseModel):
    slug: str
    name: str
    rendered_prompt: str


class UserUsageSchema(BaseModel):
    user_id: str
    usd_today: float


class UsageTodayResponse(BaseModel):
    platform_usd_today: float
    by_user: list[UserUsageSchema]
