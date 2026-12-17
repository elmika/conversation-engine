"""API routes."""

import asyncio
import json
import secrets
from collections.abc import AsyncIterator
from typing import Any, Optional

from fastapi import APIRouter, Body, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse

from app.api.schemas import (
    AdminConversationRequest,
    AdminConversationResponse,
    AdminInitSessionRequest,
    CompleteSetupResponse,
    ConsentRecordResponse,
    ConsentStatusResponse,
    ConversationListResponse,
    ConversationRenameRequest,
    ConversationRequest,
    ConversationResponse,
    ConversationRewindRequest,
    ConversationSummary,
    EndSessionResponse,
    InitSessionRequest,
    MessageSchema,
    MessagesResponse,
    ModelSchema,
    ModelsResponse,
    PromptCreateRequest,
    PromptRenderResponse,
    PromptSchema,
    PromptsResponse,
    PromptUpdateRequest,
    SessionSummarySchema,
    TimingsSchema,
    UsageTodayResponse,
    UserUsageSchema,
)
from app.application.ports import LLMPort, PromptRepo, UnitOfWork
from app.application.services import ConversationService
from app.domain.model_registry import list_models
from app.domain.pricing import estimate_cost_usd
from app.domain.prompt_template import PromptTemplateError, validate_template
from app.domain.usage_ceiling import CapExceeded, cap_message
from app.identity.application.consent import ConsentRepo, has_consented
from app.identity.infra.repo_consent import SQLAlchemyConsentRepo
from app.infra.persistence.db import get_session
from app.infra.persistence.repo_prompt import SQLAlchemyPromptRepo
from app.infra.persistence.unit_of_work import SQLAlchemyUnitOfWork
from app.infra.slot_resolver_files import FileSlotResolver
from app.learning.application.flow_orchestrator import LearningFlowOrchestrator
from app.learning.application.progress_synthesis import synthesise_progress
from app.learning.application.session_summary import build_session_summary
from app.learning.application.setup_completion import SetupCompletionError, complete_setup
from app.learning.domain.setup_flow import FRAMING_TURNS, SetupPhase, setup_phase_for_turn
from app.learning.infra.summary_snapshot import load_summary_snapshot, save_summary_snapshot
from app.settings import Settings

# Root router — healthz, models, prompts (no user prefix).
router = APIRouter()

# User-scoped router — all conversation routes live under /u/{user_id}.
user_router = APIRouter(prefix="/u/{user_id}")


def get_settings(request: Request) -> Settings:
    """Provide settings from app.state (injected in main lifespan)."""
    return request.app.state.settings


def get_llm(request: Request) -> LLMPort:
    """Provide LLM adapter from app.state (injected in main lifespan)."""
    return request.app.state.llm


def require_admin(request: Request, settings: Settings = Depends(get_settings)) -> None:
    """Gate admin-only routes behind a static bearer token.

    Fails closed: an empty settings.admin_token means "misconfigured, deny" —
    it must never be treated as "no auth required."
    """
    if not settings.admin_token:
        raise HTTPException(status_code=401, detail="Admin access is not configured")
    auth_header = request.headers.get("Authorization", "")
    scheme, _, token = auth_header.partition(" ")
    if scheme != "Bearer" or not token:
        raise HTTPException(status_code=401, detail="Missing or malformed Authorization header")
    if not secrets.compare_digest(token, settings.admin_token):
        raise HTTPException(status_code=401, detail="Invalid admin token")


# Admin-scoped, user-prefixed router — mirrors specific user_router conversation
# routes that need to accept an explicit prompt_slug/model_slug override, for
# internal test/comparison tooling (e.g. scripts/compare_outline_models.py) that
# must drive the real flow with a candidate model. require_admin on every route
# registered here, so a learner can never reach these regardless of what the
# frontend sends — the ordinary /u/{user_id}/... routes don't accept these
# fields at all (see ConversationRequest's docstring).
admin_user_router = APIRouter(prefix="/admin/u/{user_id}", dependencies=[Depends(require_admin)])


def get_uow_factory(db=Depends(get_session)):
    """Provide a UnitOfWork factory that creates UoW instances with the current session."""

    def _factory() -> UnitOfWork:
        return SQLAlchemyUnitOfWork(db)

    return _factory


def get_prompt_repo(db=Depends(get_session)) -> PromptRepo:
    """Provide a PromptRepo for the current request session."""
    return SQLAlchemyPromptRepo(db)


def get_consent_repo(db=Depends(get_session)) -> SQLAlchemyConsentRepo:
    """Provide a consent repo for the current request session."""
    return SQLAlchemyConsentRepo(db)


def require_consent(user_id: str, consent_repo: ConsentRepo = Depends(get_consent_repo)) -> None:
    """Gate conversation-creation routes behind a recorded consent record.

    Defense in depth against the frontend gate being bypassed (e.g. a direct
    API call) — the UI is expected to have already recorded consent via
    POST /u/{user_id}/consent before ever reaching one of these routes.
    The gate stays here at the edge because Chat, the layer it guards, sits
    below Identity and can't know it (ADR 0011); the check is Identity's.
    """
    if not has_consented(consent_repo, user_id):
        raise HTTPException(
            status_code=403,
            detail="Consent required before starting a conversation",
        )


def get_preview_service(
    uow_factory=Depends(get_uow_factory),
    llm: LLMPort = Depends(get_llm),
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    settings: Settings = Depends(get_settings),
) -> ConversationService:
    """ConversationService for the prompt preview admin route.

    No user_id needed — slot resolver uses 'default' so this route works
    standalone without any user context.
    """
    slot_resolver = FileSlotResolver(settings.sections_dir)
    return ConversationService(
        uow_factory=uow_factory,
        llm=llm,
        prompt_repo=prompt_repo,
        default_prompt_slug=settings.default_prompt_slug,
        default_model=settings.default_model,
        slot_resolver=slot_resolver,
        flow=LearningFlowOrchestrator(uow_factory, llm, prompt_repo, slot_resolver),
        max_history_turns=settings.max_history_turns,
        max_history_tokens=settings.max_history_tokens,
        price_fn=estimate_cost_usd,
        session_cap_usd=settings.session_spend_cap_usd,
        user_daily_cap_usd=settings.daily_user_spend_cap_usd,
        platform_daily_cap_usd=settings.daily_platform_spend_cap_usd,
    )


def get_conversation_service(
    user_id: str = "default",
    uow_factory=Depends(get_uow_factory),
    llm: LLMPort = Depends(get_llm),
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    settings: Settings = Depends(get_settings),
) -> ConversationService:
    """Provide conversation service with injected dependencies.

    user_id is injected from the path param /u/{user_id} when used under
    user_router; defaults to 'default' for root-level routes (e.g. prompt preview).
    """
    slot_resolver = FileSlotResolver(settings.sections_dir, user_id)
    return ConversationService(
        uow_factory=uow_factory,
        llm=llm,
        prompt_repo=prompt_repo,
        default_prompt_slug=settings.default_prompt_slug,
        default_model=settings.default_model,
        slot_resolver=slot_resolver,
        flow=LearningFlowOrchestrator(uow_factory, llm, prompt_repo, slot_resolver, user_id),
        max_history_turns=settings.max_history_turns,
        max_history_tokens=settings.max_history_tokens,
        user_id=user_id,
        price_fn=estimate_cost_usd,
        session_cap_usd=settings.session_spend_cap_usd,
        user_daily_cap_usd=settings.daily_user_spend_cap_usd,
        platform_daily_cap_usd=settings.daily_platform_spend_cap_usd,
    )


def _parse_md_h1(content: str) -> Optional[str]:
    """Extract the first H1 heading from markdown content.

    Strips a 'Course: ' prefix if present.
    """
    first_line = content.splitlines()[0] if content else ""
    if not first_line.startswith("# "):
        return None
    title = first_line[2:].strip()
    if title.lower().startswith("course: "):
        title = title[8:].strip()
    return title or None


def _check_input_length(messages: list[dict[str, str]], max_chars: int) -> None:
    """Raise 400 if total message content length exceeds max_chars."""
    total = sum(len(m.get("content") or "") for m in messages)
    if total > max_chars:
        raise HTTPException(
            status_code=400,
            detail=f"Total message content length ({total}) exceeds max_input_chars ({max_chars})",
        )


# ── Root routes (no user prefix) ─────────────────────────────────────────────


@router.get("/healthz")
async def healthz() -> dict[str, str]:
    """Health check."""
    return {"status": "ok"}


@router.get("/models", response_model=ModelsResponse)
async def list_models_endpoint() -> ModelsResponse:
    """List all supported models from the model registry."""
    return ModelsResponse(models=[ModelSchema(**m) for m in list_models()])


# ── User-scoped routes (/u/{user_id}/...) ────────────────────────────────────


@user_router.get("/status")
async def get_user_status(
    user_id: str,
    settings: Settings = Depends(get_settings),
) -> dict:
    """Return whether a learner profile exists for this user_id.

    Response: {"has_profile": bool}
    Frontend uses this to route new users to the setup flow.
    """
    resolver = FileSlotResolver(settings.sections_dir, user_id)
    has_profile = await asyncio.to_thread(resolver.exists, "user")
    return {"has_profile": has_profile}


@user_router.get("/consent", response_model=ConsentStatusResponse)
async def get_consent_status(
    user_id: str,
    consent_repo: SQLAlchemyConsentRepo = Depends(get_consent_repo),
) -> ConsentStatusResponse:
    """Return whether this learner has a recorded consent record.

    Checked before the frontend's root redirect — a fresh UUID has never
    consented, so the frontend shows the consent screen; a returning UUID with
    a record skips straight to chat.
    """
    consented_at = await asyncio.to_thread(consent_repo.get_consented_at, user_id)
    return ConsentStatusResponse(consented=consented_at is not None, consented_at=consented_at)


@user_router.post("/consent", response_model=ConsentRecordResponse)
async def record_consent(
    user_id: str,
    db=Depends(get_session),
    consent_repo: SQLAlchemyConsentRepo = Depends(get_consent_repo),
) -> ConsentRecordResponse:
    """Record that this learner has agreed to the consent disclosure.

    Idempotent: re-posting for an already-consented user_id is a no-op that
    returns the original timestamp, not a new one.
    """
    await asyncio.to_thread(consent_repo.record, user_id)
    await asyncio.to_thread(db.commit)
    consented_at = await asyncio.to_thread(consent_repo.get_consented_at, user_id)
    assert consented_at is not None  # just recorded (or already existed)
    return ConsentRecordResponse(consented_at=consented_at)


@user_router.post(
    "/conversations/stream",
    name="create_conversation_stream",
)
async def create_conversation_stream(  # noqa: C901  # #67
    body: ConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
    _consent: None = Depends(require_consent),
) -> StreamingResponse:
    """
    Create a new conversation and stream the first turn as SSE.

    Emits SSE events:
      - meta: conversation_id, prompt_slug
      - chunk: incremental text delta
      - done: final assistant message
    """
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _stream_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.create_and_stream(messages, None, None)
                except ValueError as e:
                    if str(e).startswith("active_conversation_exists"):
                        active_id = str(e).split(":", 1)[1] if ":" in str(e) else None
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "message": "An active conversation already exists",
                                "conversation_id": active_id,
                            },
                        ) from e
                    raise HTTPException(status_code=400, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _stream_setup
            )

            meta = {
                "conversation_id": conv_id,
                "prompt_slug": used_prompt_slug,
            }
            yield _sse_event("meta", meta)

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    # model/ttfb_ms/total_ms are still recorded server-side (the
                    # `runs` table) below — just not included in the SSE payload
                    # sent to the learner-facing client (platform-internal detail).
                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    done_payload = {
                        "conversation_id": conv_id,
                        "assistant_message": full_text,
                    }
                    yield _sse_event("done", done_payload)
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {
                    "error": {
                        "type": "internal_error",
                        "message": "An unexpected error occurred during streaming",
                    }
                },
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@user_router.post(
    "/conversations/init-stream",
    name="init_session_stream",
)
async def init_session_stream(  # noqa: C901, PLR0915  # #67
    user_id: str,
    body: InitSessionRequest = Body(default_factory=InitSessionRequest),
    service: ConversationService = Depends(get_conversation_service),
    settings: Settings = Depends(get_settings),
    _consent: None = Depends(require_consent),
) -> StreamingResponse:
    """
    Create a new conversation and stream an AI-initiated opening message.

    The LLM opens the session with a course recap and progress summary.
    No user message is stored — only the assistant's opening message lands in the conversation.

    Emits SSE events:
      - meta: conversation_id, prompt_slug
      - chunk: incremental text delta
      - done: final assistant message
    """
    # Which flow opens (setup vs. course session) is derived from profile state,
    # never client input (see InitSessionRequest's docstring) — a learner-supplied
    # prompt_slug here could otherwise force-start an arbitrary prompt instead of
    # the app's actual onboarding/lesson flow.
    resolver = FileSlotResolver(settings.sections_dir, user_id)
    has_profile = await asyncio.to_thread(resolver.exists, "user")
    requested_slug = "course-session-init" if has_profile else "user-profile-collection"
    # Resolve conversation name from course content (a Learning concern, still at the edge).
    # Skip for setup conversations — the user has no course file yet.
    course_content = resolver.resolve("course") if has_profile else None
    conv_name = _parse_md_h1(course_content) if course_content else None

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _stream_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.create_and_stream_init(requested_slug, None, name=conv_name)
                except ValueError as e:
                    if str(e).startswith("active_conversation_exists"):
                        active_id = str(e).split(":", 1)[1] if ":" in str(e) else None
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "message": "An active conversation already exists",
                                "conversation_id": active_id,
                            },
                        ) from e
                    raise HTTPException(status_code=400, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _stream_setup
            )

            yield _sse_event(
                "meta",
                {
                    "conversation_id": conv_id,
                    "prompt_slug": used_prompt_slug,
                },
            )

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    # model/ttfb_ms/total_ms are still recorded server-side (the
                    # `runs` table) below — just not included in the SSE payload
                    # sent to the learner-facing client (platform-internal detail).
                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    yield _sse_event(
                        "done",
                        {
                            "conversation_id": conv_id,
                            "assistant_message": full_text,
                        },
                    )
                elif ev.get("type") == "error":
                    yield _sse_event(
                        "done",
                        {
                            "error": {
                                "type": ev.get("error_type", "stream_error"),
                                "message": ev.get("error_message", "Stream error"),
                            }
                        },
                    )
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {"error": {"type": "internal_error", "message": "An unexpected error occurred"}},
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@user_router.post("/conversations", name="create_conversation", response_model=ConversationResponse)
async def create_conversation(
    body: ConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
    _consent: None = Depends(require_consent),
) -> ConversationResponse:
    """Create a new conversation and handle the first turn (non-streaming)."""
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    try:
        conversation_id, assistant_message, model, ttfb_ms, total_ms = await asyncio.to_thread(
            service.create_and_chat,
            messages,
            None,
            None,
        )
    except ValueError as e:
        if str(e).startswith("active_conversation_exists"):
            active_id = str(e).split(":", 1)[1] if ":" in str(e) else None
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "An active conversation already exists",
                    "conversation_id": active_id,
                },
            ) from e
        raise HTTPException(status_code=400, detail=str(e)) from e

    # model/ttfb_ms/total_ms are still recorded server-side (the `runs` table,
    # inside create_and_chat's own transaction) — just not returned to the
    # learner-facing client (platform-internal detail).
    return ConversationResponse(
        conversation_id=conversation_id,
        assistant_message=assistant_message,
    )


async def _iter_in_thread(sync_iter):
    """Drive a blocking synchronous iterator from a background thread so the event
    loop stays free to flush already-queued output (e.g. the `meta` SSE frame)
    while waiting on a slow synchronous call (the OpenAI SDK's streaming client).
    """
    it = iter(sync_iter)
    loop = asyncio.get_event_loop()
    _DONE = object()
    while True:
        item = await loop.run_in_executor(None, next, it, _DONE)
        if item is _DONE:
            return
        yield item


def _sse_event(event: str, data: dict[str, Any]) -> str:
    """Format a server-sent event."""
    return f"event: {event}\ndata: {json.dumps(data)}\n\n"


def _sse_http_error(exc: HTTPException) -> str:
    """Format an HTTPException as a terminal SSE done error event."""
    detail = exc.detail
    msg = detail.get("message", str(detail)) if isinstance(detail, dict) else str(detail)
    error: dict[str, Any] = {"type": "http_error", "status_code": exc.status_code, "message": msg}
    if exc.status_code == 409 and isinstance(detail, dict) and detail.get("conversation_id"):
        error["conversation_id"] = detail["conversation_id"]
    return _sse_event("done", {"error": error})


@user_router.post(
    "/conversations/{conversation_id}",
    name="append_conversation_turn",
    response_model=ConversationResponse,
)
async def append_conversation_turn(
    conversation_id: str,
    body: ConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> ConversationResponse:
    """Append a new turn to an existing conversation (non-streaming)."""
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    def _run() -> tuple[str, str, str, int, int]:
        try:
            return service.append_and_chat(conversation_id, messages, None, None)
        except PromptTemplateError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ValueError as e:
            if str(e) == "conversation_ended":
                raise HTTPException(status_code=409, detail="Conversation has ended") from e
            raise HTTPException(status_code=404, detail=str(e)) from e

    # model/ttfb_ms/total_ms are still recorded server-side (the `runs` table,
    # inside append_and_chat's own transaction) — just not returned to the
    # learner-facing client (platform-internal detail).
    conv_id, assistant_message, model, ttfb_ms, total_ms = await asyncio.to_thread(_run)
    return ConversationResponse(
        conversation_id=conv_id,
        assistant_message=assistant_message,
    )


@user_router.post(
    "/conversations/{conversation_id}/stream",
    name="append_conversation_turn_stream",
)
async def append_conversation_turn_stream(  # noqa: C901, PLR0915  # #67
    conversation_id: str,
    body: ConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> StreamingResponse:
    """
    Append a new turn to an existing conversation with streaming SSE output.

    Emits SSE events:
      - meta: conversation_id, prompt_slug
      - chunk: incremental text delta
      - done: final assistant message
    """
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _stream_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.append_and_stream(conversation_id, messages, None, None)
                except PromptTemplateError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
                except ValueError as e:
                    if str(e) == "conversation_ended":
                        raise HTTPException(status_code=409, detail="Conversation has ended") from e
                    raise HTTPException(status_code=404, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _stream_setup
            )

            meta = {
                "conversation_id": conv_id,
                "prompt_slug": used_prompt_slug,
            }
            yield _sse_event("meta", meta)

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    # model/ttfb_ms/total_ms are still recorded server-side (the
                    # `runs` table) below — just not included in the SSE payload
                    # sent to the learner-facing client (platform-internal detail).
                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    done_payload = {
                        "conversation_id": conv_id,
                        "assistant_message": full_text,
                    }
                    yield _sse_event("done", done_payload)

            # The reply has already streamed, so this adds no latency for the learner.
            await asyncio.to_thread(service.after_turn, conv_id)
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {
                    "error": {
                        "type": "internal_error",
                        "message": "An unexpected error occurred during streaming",
                    }
                },
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@user_router.post(
    "/conversations/{conversation_id}/rewind/stream",
    name="rewind_conversation_stream",
)
async def rewind_conversation_stream(  # noqa: C901  # #67
    conversation_id: str,
    body: ConversationRewindRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> StreamingResponse:
    """
    Rewind a conversation to a past user message, replace it with new content, and stream.

    Deletes message_id and all subsequent messages, appends new content as a user
    message, then streams the assistant response as SSE.

    Emits SSE events:
      - meta: conversation_id, prompt_slug
      - chunk: incremental text delta
      - done: final assistant message
    """

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _rewind_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.rewind_and_stream(
                        conversation_id, body.message_id, body.content, None, None
                    )
                except PromptTemplateError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
                except ValueError as e:
                    if str(e) == "conversation_ended":
                        raise HTTPException(status_code=409, detail="Conversation has ended") from e
                    raise HTTPException(status_code=404, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _rewind_setup
            )

            meta = {
                "conversation_id": conv_id,
                "prompt_slug": used_prompt_slug,
            }
            yield _sse_event("meta", meta)

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    # model/ttfb_ms/total_ms are still recorded server-side (the
                    # `runs` table) below — just not included in the SSE payload
                    # sent to the learner-facing client (platform-internal detail).
                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    done_payload = {
                        "conversation_id": conv_id,
                        "assistant_message": full_text,
                    }
                    yield _sse_event("done", done_payload)
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {
                    "error": {
                        "type": "internal_error",
                        "message": "An unexpected error occurred during streaming",
                    }
                },
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@user_router.get("/conversations", response_model=ConversationListResponse)
async def list_conversations(
    user_id: str,
    page: int = 1,
    page_size: int = 20,
    uow_factory=Depends(get_uow_factory),
) -> ConversationListResponse:
    """List conversations for user_id with pagination, ordered by created_at DESC."""

    def _run() -> tuple[list[dict], int]:
        with uow_factory() as uow:
            return uow.repo.list_conversations(user_id, page, page_size)

    rows, total = await asyncio.to_thread(_run)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                id=r["id"],
                name=r.get("name"),
                created_at=r["created_at"],
                last_activity=r.get("last_activity"),
                first_message=r.get("first_message"),
                ended_at=r.get("ended_at"),
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@user_router.delete("/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    user_id: str,
    conversation_id: str,
    uow_factory=Depends(get_uow_factory),
) -> None:
    """Delete a conversation and all its messages. No-op if not owned by user_id."""

    def _run() -> None:
        with uow_factory() as uow:
            uow.repo.delete_conversation(conversation_id, user_id)
            uow.commit()

    await asyncio.to_thread(_run)


@user_router.patch("/conversations/{conversation_id}", response_model=ConversationSummary)
async def rename_conversation(
    user_id: str,
    conversation_id: str,
    body: ConversationRenameRequest,
    uow_factory=Depends(get_uow_factory),
) -> ConversationSummary:
    """Rename a conversation. Returns 404 if not found or not owned by user_id."""

    def _run() -> None:
        with uow_factory() as uow:
            if uow.repo.get_conversation(conversation_id, user_id) is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            uow.repo.rename_conversation(conversation_id, body.name, user_id)
            uow.commit()

    await asyncio.to_thread(_run)
    return ConversationSummary(id=conversation_id, name=body.name, created_at="")


@user_router.get("/conversations/{conversation_id}/messages", response_model=MessagesResponse)
async def get_conversation_messages(
    user_id: str,
    conversation_id: str,
    uow_factory=Depends(get_uow_factory),
) -> MessagesResponse:
    """Get all messages for a conversation, ordered by id ASC.

    Returns 404 if not owned by user_id.
    """

    def _run() -> tuple[list[dict], Optional[dict]]:
        with uow_factory() as uow:
            conv = uow.repo.get_conversation(conversation_id, user_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            msgs = uow.repo.get_messages_with_metadata(conversation_id, user_id)
            return msgs, conv

    msgs, conv = await asyncio.to_thread(_run)
    return MessagesResponse(
        conversation_id=conversation_id,
        ended_at=conv["ended_at"] if conv else None,
        prompt_slug=conv["prompt_slug"] if conv else None,
        messages=[
            MessageSchema(
                id=m["id"],
                role=m["role"],
                content=m["content"],
                created_at=m["created_at"],
            )
            for m in msgs
        ],
    )


@user_router.post(
    "/conversations/{conversation_id}/end-session",
    response_model=EndSessionResponse,
)
async def end_session(  # noqa: PLR0913  # #93
    user_id: str,
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service),
    settings: Settings = Depends(get_settings),
    llm: LLMPort = Depends(get_llm),
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
) -> EndSessionResponse:
    """
    End a conversation session.

    Marks the conversation as ended, runs progress synthesis synchronously, then
    returns the updated session summary. Synthesis is synchronous so the summary
    always reflects the completed session — the learner sees the correct next step
    immediately. Returns 409 if the conversation is already ended.
    """

    def _end() -> list[dict]:
        try:
            return service.end_conversation(conversation_id)
        except ValueError as e:
            if str(e) == "conversation_ended":
                raise HTTPException(status_code=409, detail="Conversation has already ended") from e
            raise HTTPException(status_code=404, detail=str(e)) from e

    messages = await asyncio.to_thread(_end)
    await asyncio.to_thread(
        synthesise_progress,
        messages,
        FileSlotResolver(settings.sections_dir, user_id),
        llm,
        prompt_repo,
        settings.sections_dir,
        settings.wrap_up_model,
        user_id,
    )
    summary_data = await asyncio.to_thread(
        build_session_summary, FileSlotResolver(settings.sections_dir, user_id)
    )
    # Freeze it: the course/progress files it's built from change with every later session.
    await asyncio.to_thread(
        save_summary_snapshot, settings.sections_dir, user_id, conversation_id, summary_data
    )
    return EndSessionResponse(status="ended", summary=SessionSummarySchema(**summary_data))


@user_router.post(
    "/conversations/{conversation_id}/complete-setup",
    response_model=CompleteSetupResponse,
)
async def complete_setup_route(  # noqa: PLR0913  # #93
    user_id: str,
    conversation_id: str,
    service: ConversationService = Depends(get_conversation_service),
    settings: Settings = Depends(get_settings),
    llm: LLMPort = Depends(get_llm),
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
) -> CompleteSetupResponse:
    """
    Complete the setup flow: run profile + outline extraction, write section files,
    and mark the conversation ended.

    SYNCHRONOUS by design — the learner is blocked on this before the first course
    session can begin, and follow-up prompts require sections/user/<user_id>.md
    and sections/course/<user_id>.md to exist. Two extraction LLM calls run before
    the response returns. Returns 409 if the conversation is already ended, or 400
    if the framing Q&A isn't finished yet (see setup_flow.setup_phase_for_turn) —
    calling this before the outline phase would run extraction against a partial
    transcript and silently write a garbage course/profile (docs/roadmap.md item 6).

    Ordering matters: extraction + file writes run FIRST, and the conversation is
    ended LAST. If extraction/writes fail, the conversation stays active and the
    learner can retry — nothing is left half-finished.
    """

    def _load_messages() -> list[dict]:
        try:
            return service.get_active_messages(conversation_id)
        except ValueError as e:
            if str(e) == "conversation_ended":
                raise HTTPException(status_code=409, detail="Conversation has already ended") from e
            raise HTTPException(status_code=404, detail=str(e)) from e

    messages = await asyncio.to_thread(_load_messages)

    total_user_turns = sum(1 for m in messages if m["role"] == "user")
    if setup_phase_for_turn(total_user_turns) is not SetupPhase.OUTLINE:
        raise HTTPException(
            status_code=400,
            detail=(
                f"Setup isn't ready to complete yet — the framing questions "
                f"aren't finished ({total_user_turns}/{FRAMING_TURNS} answered)."
            ),
        )

    try:
        await asyncio.to_thread(
            complete_setup,
            messages,
            prompt_repo,
            llm,
            settings.sections_dir,
            user_id,
        )
    except SetupCompletionError as e:
        raise HTTPException(status_code=500, detail=str(e)) from e

    # Profile + course files are now durably written — safe to end the conversation.
    def _end() -> None:
        try:
            service.end_conversation(conversation_id)
        except ValueError as e:
            if str(e) == "conversation_ended":
                raise HTTPException(status_code=409, detail="Conversation has already ended") from e
            raise HTTPException(status_code=404, detail=str(e)) from e

    await asyncio.to_thread(_end)

    return CompleteSetupResponse(status="completed")


@user_router.get(
    "/conversations/{conversation_id}/summary",
    response_model=SessionSummarySchema,
)
async def get_session_summary(
    user_id: str,
    conversation_id: str,
    uow_factory=Depends(get_uow_factory),
    settings: Settings = Depends(get_settings),
) -> SessionSummarySchema:
    """Return the session summary saved when this conversation ended.

    404 if none was saved (a setup conversation, or one ended before snapshots existed):
    rebuilding it now would show the learner's current state, not this session's.
    """

    def _check() -> None:
        with uow_factory() as uow:
            conv = uow.repo.get_conversation(conversation_id, user_id)
            if not conv:
                raise HTTPException(status_code=404, detail="Conversation not found")
            if not conv["ended_at"]:
                raise HTTPException(status_code=409, detail="Conversation has not ended")

    await asyncio.to_thread(_check)
    try:
        summary_data = await asyncio.to_thread(
            load_summary_snapshot, settings.sections_dir, user_id, conversation_id
        )
    except ValueError as e:
        raise HTTPException(status_code=404, detail="Conversation not found") from e
    if summary_data is None:
        raise HTTPException(status_code=404, detail="No summary was saved for this conversation")
    return SessionSummarySchema(**summary_data)


# ── Prompt admin routes (root, no user prefix) ────────────────────────────────


@router.get("/prompts", response_model=PromptsResponse)
async def list_prompts(
    all: bool = False,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
) -> PromptsResponse:
    """List prompts. By default returns only active prompts; pass ?all=true to include disabled."""
    rows = await asyncio.to_thread(prompt_repo.list_prompts, all)
    prompts = [
        PromptSchema(
            slug=r["slug"],
            name=r["name"],
            system_prompt=r["system_prompt"],
            model=r.get("model"),
            is_active=r.get("is_active", True),
        )
        for r in rows
    ]
    return PromptsResponse(prompts=prompts)


@router.post("/prompts", response_model=PromptSchema, status_code=201)
async def create_prompt(
    body: PromptCreateRequest,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    db=Depends(get_session),
    _admin: None = Depends(require_admin),
) -> PromptSchema:
    """Create a new prompt persona."""
    try:
        validate_template(body.system_prompt)
    except PromptTemplateError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    try:
        await asyncio.to_thread(
            prompt_repo.create, body.slug, body.name, body.system_prompt, body.model
        )
        await asyncio.to_thread(db.commit)
    except ValueError as e:
        raise HTTPException(status_code=409, detail=str(e)) from e
    return PromptSchema(
        slug=body.slug,
        name=body.name,
        system_prompt=body.system_prompt,
        model=body.model,
        is_active=True,
    )


@router.get("/admin/usage/today", response_model=UsageTodayResponse)
async def get_usage_today(
    uow_factory=Depends(get_uow_factory),
    _admin: None = Depends(require_admin),
) -> UsageTodayResponse:
    """Today's (UTC) $ spend, platform-wide and broken down by user.

    Minimal admin spend visibility — not a full cost dashboard, just enough to
    sanity-check spend before/during the pilot.
    """

    def _query() -> UsageTodayResponse:
        with uow_factory() as uow:
            platform_usd_today = uow.repo.get_platform_daily_spend_usd(estimate_cost_usd)
            user_ids = uow.repo.get_user_ids_with_runs_today()
            by_user = [
                UserUsageSchema(
                    user_id=user_id,
                    usd_today=uow.repo.get_user_daily_spend_usd(user_id, estimate_cost_usd),
                )
                for user_id in user_ids
            ]
        return UsageTodayResponse(platform_usd_today=platform_usd_today, by_user=by_user)

    return await asyncio.to_thread(_query)


@router.get("/admin/conversations", response_model=ConversationListResponse)
async def admin_list_conversations(
    page: int = 1,
    page_size: int = 20,
    uow_factory=Depends(get_uow_factory),
    _admin: None = Depends(require_admin),
) -> ConversationListResponse:
    """All conversations across all users — admin support/QA read access."""

    def _run() -> tuple[list[dict], int]:
        with uow_factory() as uow:
            return uow.repo.list_all_conversations(page, page_size)

    rows, total = await asyncio.to_thread(_run)
    return ConversationListResponse(
        conversations=[
            ConversationSummary(
                id=r["id"],
                name=r.get("name"),
                created_at=r["created_at"],
                last_activity=r.get("last_activity"),
                first_message=r.get("first_message"),
                ended_at=r.get("ended_at"),
                user_id=r.get("user_id"),
            )
            for r in rows
        ],
        total=total,
        page=page,
        page_size=page_size,
    )


@router.get("/admin/conversations/{conversation_id}/messages", response_model=MessagesResponse)
async def admin_get_conversation_messages(
    conversation_id: str,
    uow_factory=Depends(get_uow_factory),
    _admin: None = Depends(require_admin),
) -> MessagesResponse:
    """Any conversation's transcript, regardless of owner — admin support/QA read access."""

    def _run() -> tuple[list[dict], Optional[dict]]:
        with uow_factory() as uow:
            conv = uow.repo.get_conversation_any_owner(conversation_id)
            if conv is None:
                raise HTTPException(status_code=404, detail="Conversation not found")
            msgs = uow.repo.get_messages_with_metadata(conversation_id, conv["user_id"])
            return msgs, conv

    msgs, conv = await asyncio.to_thread(_run)
    return MessagesResponse(
        conversation_id=conversation_id,
        ended_at=conv["ended_at"] if conv else None,
        prompt_slug=conv["prompt_slug"] if conv else None,
        messages=[
            MessageSchema(
                id=m["id"], role=m["role"], content=m["content"], created_at=m["created_at"]
            )
            for m in msgs
        ],
    )


# --- Admin conversation-turn routes -----------------------------------------
# Mirror the /u/{user_id}/conversations/... routes above, but accept an explicit
# prompt_slug/model_slug override (AdminConversationRequest / AdminInitSessionRequest)
# and require the admin bearer token (admin_user_router's dependency). Exist
# solely for internal test/comparison tooling that needs to drive the real flow
# against a specific prompt or candidate model — e.g. scripts/compare_outline_models.py,
# scripts/smoke_lesson_lifecycle.py, and tests that exercise template/flow wiring
# through the real endpoint rather than re-implementing it. A learner can never
# reach these: the ordinary routes don't accept these fields at all.


@admin_user_router.post(
    "/conversations", name="admin_create_conversation", response_model=AdminConversationResponse
)
async def admin_create_conversation(
    user_id: str,
    body: AdminConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> AdminConversationResponse:
    """Create a new conversation and handle the first turn (non-streaming, admin-only)."""
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    try:
        conversation_id, assistant_message, model, ttfb_ms, total_ms = await asyncio.to_thread(
            service.create_and_chat,
            messages,
            body.prompt_slug,
            body.model_slug,
        )
    except ValueError as e:
        if str(e).startswith("active_conversation_exists"):
            active_id = str(e).split(":", 1)[1] if ":" in str(e) else None
            raise HTTPException(
                status_code=409,
                detail={
                    "message": "An active conversation already exists",
                    "conversation_id": active_id,
                },
            ) from e
        raise HTTPException(status_code=400, detail=str(e)) from e

    return AdminConversationResponse(
        conversation_id=conversation_id,
        assistant_message=assistant_message,
        model=model,
        timings=TimingsSchema(ttfb_ms=ttfb_ms, total_ms=total_ms),
    )


@admin_user_router.post("/conversations/init-stream", name="admin_init_session_stream")
async def admin_init_session_stream(  # noqa: C901  # #67
    user_id: str,
    body: AdminInitSessionRequest = Body(default_factory=AdminInitSessionRequest),
    service: ConversationService = Depends(get_conversation_service),
    settings: Settings = Depends(get_settings),
) -> StreamingResponse:
    """Create a new conversation and stream an AI-initiated opening message (admin-only).

    Unlike the learner-facing init-stream, this honors an explicit prompt_slug —
    needed to drive e.g. the setup flow (`user-profile-collection`) directly for
    testing, rather than always deriving it from profile state.

    Registered before admin_append_conversation_turn below: this static path
    ("init-stream") must be matched before that route's dynamic
    {conversation_id} segment, or FastAPI/Starlette's registration-order
    matching would treat "init-stream" as a literal conversation_id instead.
    """
    requested_slug = body.prompt_slug or "course-session-init"
    course_content = FileSlotResolver(settings.sections_dir, user_id).resolve("course")
    conv_name = _parse_md_h1(course_content) if course_content else None

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _stream_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.create_and_stream_init(
                        requested_slug, body.model_slug, name=conv_name
                    )
                except ValueError as e:
                    if str(e).startswith("active_conversation_exists"):
                        active_id = str(e).split(":", 1)[1] if ":" in str(e) else None
                        raise HTTPException(
                            status_code=409,
                            detail={
                                "message": "An active conversation already exists",
                                "conversation_id": active_id,
                            },
                        ) from e
                    raise HTTPException(status_code=400, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _stream_setup
            )

            yield _sse_event(
                "meta",
                {
                    "conversation_id": conv_id,
                    "model": resolved_model,
                    "prompt_slug": used_prompt_slug,
                },
            )

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    yield _sse_event(
                        "done",
                        {
                            "conversation_id": conv_id,
                            "assistant_message": full_text,
                            "model": model,
                            "timings": {"ttfb_ms": ttfb_ms, "total_ms": total_ms},
                        },
                    )
                elif ev.get("type") == "error":
                    yield _sse_event(
                        "done",
                        {
                            "error": {
                                "type": ev.get("error_type", "stream_error"),
                                "message": ev.get("error_message", "Stream error"),
                            }
                        },
                    )
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {"error": {"type": "internal_error", "message": "An unexpected error occurred"}},
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@admin_user_router.post(
    "/conversations/{conversation_id}",
    name="admin_append_conversation_turn",
    response_model=AdminConversationResponse,
)
async def admin_append_conversation_turn(
    conversation_id: str,
    user_id: str,
    body: AdminConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> AdminConversationResponse:
    """Append a new turn to an existing conversation (non-streaming, admin-only)."""
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    def _run() -> tuple[str, str, str, int, int]:
        try:
            return service.append_and_chat(
                conversation_id, messages, body.prompt_slug, body.model_slug
            )
        except PromptTemplateError as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        except ValueError as e:
            if str(e) == "conversation_ended":
                raise HTTPException(status_code=409, detail="Conversation has ended") from e
            raise HTTPException(status_code=404, detail=str(e)) from e

    conv_id, assistant_message, model, ttfb_ms, total_ms = await asyncio.to_thread(_run)
    return AdminConversationResponse(
        conversation_id=conv_id,
        assistant_message=assistant_message,
        model=model,
        timings=TimingsSchema(ttfb_ms=ttfb_ms, total_ms=total_ms),
    )


@admin_user_router.post(
    "/conversations/{conversation_id}/stream", name="admin_append_conversation_turn_stream"
)
async def admin_append_conversation_turn_stream(  # noqa: C901, PLR0915  # #67
    conversation_id: str,
    user_id: str,
    body: AdminConversationRequest,
    settings: Settings = Depends(get_settings),
    service: ConversationService = Depends(get_conversation_service),
) -> StreamingResponse:
    """Append a new turn to an existing conversation with streaming SSE output (admin-only)."""
    messages = [{"role": m.role, "content": m.content} for m in body.messages]
    _check_input_length(messages, settings.max_input_chars)

    async def event_generator() -> AsyncIterator[str]:  # noqa: C901  # #67
        try:

            def _stream_setup() -> tuple[str, Any, str, str, UnitOfWork]:
                try:
                    return service.append_and_stream(
                        conversation_id, messages, body.prompt_slug, body.model_slug
                    )
                except PromptTemplateError as e:
                    raise HTTPException(status_code=400, detail=str(e)) from e
                except ValueError as e:
                    if str(e) == "conversation_ended":
                        raise HTTPException(status_code=409, detail="Conversation has ended") from e
                    raise HTTPException(status_code=404, detail=str(e)) from e

            conv_id, events, used_prompt_slug, resolved_model, uow = await asyncio.to_thread(
                _stream_setup
            )

            meta = {
                "conversation_id": conv_id,
                "model": resolved_model,
                "prompt_slug": used_prompt_slug,
            }
            yield _sse_event("meta", meta)

            assistant_text_parts: list[str] = []
            ttfb_ms = 0
            total_ms = 0
            model = resolved_model

            async for ev in _iter_in_thread(events):
                if ev.get("type") == "delta":
                    delta = ev.get("delta", "")
                    if not delta:
                        continue
                    assistant_text_parts.append(delta)
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]
                    yield _sse_event("chunk", {"delta": delta})
                elif ev.get("type") == "final":
                    full_text = ev.get("text", "") or "".join(assistant_text_parts)
                    if ev.get("model"):
                        model = ev["model"]
                    if ev.get("ttfb_ms"):
                        ttfb_ms = ev["ttfb_ms"]
                    if ev.get("total_ms"):
                        total_ms = ev["total_ms"]

                    await asyncio.to_thread(
                        service.persist_stream_result,
                        uow,
                        conv_id,
                        full_text,
                        used_prompt_slug,
                        model,
                        ttfb_ms,
                        total_ms,
                        ev.get("input_tokens", 0),
                        ev.get("output_tokens", 0),
                    )
                    done_payload = {
                        "conversation_id": conv_id,
                        "assistant_message": full_text,
                        "model": model,
                        "timings": {"ttfb_ms": ttfb_ms, "total_ms": total_ms},
                    }
                    yield _sse_event("done", done_payload)
        except CapExceeded as exc:
            yield _sse_event(
                "done", {"error": {"type": "usage_cap_exceeded", "message": cap_message(exc.scope)}}
            )
        except HTTPException as exc:
            yield _sse_http_error(exc)
        except Exception:
            yield _sse_event(
                "done",
                {
                    "error": {
                        "type": "internal_error",
                        "message": "An unexpected error occurred during streaming",
                    }
                },
            )
            raise

    return StreamingResponse(event_generator(), media_type="text/event-stream")


@router.get("/prompts/{slug}/render", response_model=PromptRenderResponse)
async def render_prompt_preview(
    slug: str,
    conversation_id: Optional[str] = None,
    service: ConversationService = Depends(get_preview_service),
    _admin: None = Depends(require_admin),
) -> PromptRenderResponse:
    """Return the prompt's system_prompt with all template variables resolved.

    Pass ?conversation_id= to anchor time:conversation-start and
    time:lesson-time-spent to a specific conversation's start time.
    """

    def _run() -> dict:
        try:
            return service.preview_prompt(slug, conversation_id)
        except ValueError as e:
            raise HTTPException(status_code=404, detail=str(e)) from e

    result = await asyncio.to_thread(_run)
    return PromptRenderResponse(**result)


@router.put("/prompts/{slug}", response_model=PromptSchema)
async def update_prompt(
    slug: str,
    body: PromptUpdateRequest,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    db=Depends(get_session),
    _admin: None = Depends(require_admin),
) -> PromptSchema:
    """Update name, system_prompt, and/or model of an existing prompt."""
    try:
        validate_template(body.system_prompt)
    except PromptTemplateError as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    updated = await asyncio.to_thread(
        prompt_repo.update, slug, body.name, body.system_prompt, body.model
    )
    if not updated:
        raise HTTPException(status_code=404, detail=f"Prompt '{slug}' not found")
    await asyncio.to_thread(db.commit)
    row = await asyncio.to_thread(prompt_repo.get_prompt, slug)
    return PromptSchema(
        slug=row["slug"],
        name=row["name"],
        system_prompt=row["system_prompt"],
        model=row.get("model"),
        is_active=row.get("is_active", True),
    )


@router.patch("/prompts/{slug}/disable", response_model=PromptSchema)
async def disable_prompt(
    slug: str,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    db=Depends(get_session),
    _admin: None = Depends(require_admin),
) -> PromptSchema:
    """Soft-delete a prompt by setting is_active=False."""
    found = await asyncio.to_thread(prompt_repo.set_active, slug, False)
    if not found:
        raise HTTPException(status_code=404, detail=f"Prompt '{slug}' not found")
    await asyncio.to_thread(db.commit)
    row = await asyncio.to_thread(prompt_repo.get_prompt, slug)
    return PromptSchema(
        slug=row["slug"],
        name=row["name"],
        system_prompt=row["system_prompt"],
        model=row.get("model"),
        is_active=row.get("is_active", False),
    )


@router.patch("/prompts/{slug}/enable", response_model=PromptSchema)
async def enable_prompt(
    slug: str,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    db=Depends(get_session),
    _admin: None = Depends(require_admin),
) -> PromptSchema:
    """Re-enable a disabled prompt by setting is_active=True."""
    found = await asyncio.to_thread(prompt_repo.set_active, slug, True)
    if not found:
        raise HTTPException(status_code=404, detail=f"Prompt '{slug}' not found")
    await asyncio.to_thread(db.commit)
    row = await asyncio.to_thread(prompt_repo.get_prompt, slug)
    return PromptSchema(
        slug=row["slug"],
        name=row["name"],
        system_prompt=row["system_prompt"],
        model=row.get("model"),
        is_active=row.get("is_active", True),
    )


@router.delete("/prompts/{slug}", status_code=204)
async def delete_prompt(
    slug: str,
    prompt_repo: PromptRepo = Depends(get_prompt_repo),
    db=Depends(get_session),
    _admin: None = Depends(require_admin),
) -> None:
    """Hard-delete a prompt. Returns 409 if the prompt has been used in any conversation."""
    used = await asyncio.to_thread(prompt_repo.is_used_in_runs, slug)
    if used:
        raise HTTPException(status_code=409, detail="Prompt has been used in conversations")
    deleted = await asyncio.to_thread(prompt_repo.delete, slug)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Prompt '{slug}' not found")
    await asyncio.to_thread(db.commit)
