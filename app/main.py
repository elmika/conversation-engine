"""Application entrypoint. Infra is created here and injected via app.state."""

import logging
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.responses import JSONResponse

import app.infra.persistence.db as _db
from app.api.middleware import RequestIdAndTimingMiddleware
from app.api.onboarding_routes import onboarding_router
from app.api.routes import admin_user_router, router, user_router
from app.identity.infra.models import Base as IdentityBase
from app.infra.llm_anthropic import AnthropicLLMAdapter
from app.infra.llm_fake import FakeLLMAdapter
from app.infra.llm_openai import OpenAILLMAdapter
from app.infra.llm_router import RoutingLLMAdapter
from app.infra.logging import setup_logging
from app.infra.migrations import run_migrations
from app.infra.persistence.db import Base, get_engine, init_engine
from app.infra.prompt_seeder import seed_prompts_from_directory
from app.learning.infra.models import Base as LearningBase
from app.settings import Settings

logger = logging.getLogger(__name__)


async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    """Log unhandled exception with request_id and return an error envelope.

    We preserve HTTPException status codes/details, and fall back to 500 for unknown errors.
    """
    request_id = getattr(request.state, "request_id", None)
    logger.exception(
        "unhandled exception",
        extra={"request_id": request_id, "path": request.url.path},
    )

    if isinstance(exc, HTTPException):
        body: dict[str, Any] = {"detail": exc.detail}
        if request_id:
            body["request_id"] = request_id
        return JSONResponse(status_code=exc.status_code, content=body)

    body: dict[str, Any] = {"detail": "Internal server error"}  # type: ignore[no-redef]  # #147
    if request_id:
        body["request_id"] = request_id
    return JSONResponse(status_code=500, content=body)


def _build_llm(settings: Settings) -> RoutingLLMAdapter:
    """Build the LLM router. The fake LLM sits behind it too, so model routing still runs."""
    if settings.llm_adapter == "fake":
        logger.warning("Using the fake LLM: replies come from %s", settings.llm_fake_replies_dir)
        fake = FakeLLMAdapter(settings)
        return RoutingLLMAdapter(fake, fake, settings.default_model)
    return RoutingLLMAdapter(
        OpenAILLMAdapter(settings), AnthropicLLMAdapter(settings), settings.default_model
    )


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Lifespan: setup logging, database, and inject infra into app.state."""
    setup_logging()

    settings = Settings()
    init_engine(settings.database_url)
    engine = get_engine()
    Base.metadata.create_all(bind=engine)
    IdentityBase.metadata.create_all(bind=engine)  # Identity's tables, same database
    LearningBase.metadata.create_all(bind=engine)  # Learning's too
    run_migrations(engine)

    with _db.SessionLocal() as session:  # type: ignore[misc]  # #147
        seed_prompts_from_directory(Path(settings.prompts_dir), session)

    # Inject infra so routes depend on app.state instead of constructing adapters.
    app.state.settings = settings
    app.state.llm = _build_llm(settings)

    yield
    # teardown if any


def create_app() -> FastAPI:
    """Create and configure FastAPI app."""
    app = FastAPI(title="Low-Latency Chat", lifespan=lifespan)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    app.add_middleware(RequestIdAndTimingMiddleware)
    app.include_router(router, tags=["api"])
    app.include_router(onboarding_router, tags=["onboarding"])
    app.include_router(user_router, tags=["conversations"])
    app.include_router(admin_user_router, tags=["admin"])
    return app


app = create_app()
