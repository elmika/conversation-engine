"""Pytest fixtures."""

import os
from collections.abc import Iterable
from pathlib import Path
from typing import Optional
from unittest.mock import patch

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import text

from app.application.ports import LLMResult, StreamEvent

# In-memory SQLite for tests (db.init_engine uses StaticPool so one connection is shared).
os.environ.setdefault("DATABASE_URL", "sqlite:///:memory:")

# Static admin token for tests exercising admin-gated routes.
os.environ.setdefault("ADMIN_TOKEN", "test-admin-token")

# Stable user_id used across all HTTP-level tests.
TEST_USER = "test-user"

TEST_ADMIN_TOKEN = "test-admin-token"
ADMIN_HEADERS = {"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"}


class FakeLLM:
    """Test double for LLMPort — never constructs a provider client or hits the network.

    The lifespan builds this instead of OpenAILLMAdapter and AnthropicLLMAdapter
    under test (see _no_real_llm_in_tests), so the suite needs no OPENAI_API_KEY
    or ANTHROPIC_API_KEY and never talks to an external service. Tests that
    assert on specific model output override `get_llm` with their own mock; this
    fake just lets the app boot and serves tests that don't care what the model
    returns.
    """

    def __init__(self, settings: object = None) -> None:  # matches <Provider>LLMAdapter(settings)
        pass

    def complete(
        self, instructions: str, messages: list[dict[str, str]], model: Optional[str] = None
    ) -> LLMResult:
        return LLMResult(
            text="",
            model=model or "fake",
            ttfb_ms=0,
            total_ms=0,
            input_tokens=0,
            output_tokens=0,
        )

    def stream(
        self, instructions: str, messages: list[dict[str, str]], model: Optional[str] = None
    ) -> Iterable[StreamEvent]:
        yield StreamEvent(
            type="final",
            text="",
            model=model or "fake",
            ttfb_ms=0,
            total_ms=0,
            input_tokens=0,
            output_tokens=0,
        )


@pytest.fixture(autouse=True, scope="session")
def _no_real_llm_in_tests():
    """Make the app lifespan build a FakeLLM for every provider (OpenAI and Anthropic).

    Keeps unit tests off the external services: no credentials required, no
    network. Production is unaffected — it still builds the real adapters.
    tests/test_no_real_llm.py fails if a provider is ever left real.
    """
    with (
        patch("app.main.OpenAILLMAdapter", FakeLLM),
        patch("app.main.AnthropicLLMAdapter", FakeLLM),
    ):
        yield FakeLLM


# Imported after the env defaults above, so they are set before any app module loads.
from app.api.routes import require_consent  # noqa: E402
from app.main import app  # noqa: E402


@pytest.fixture(autouse=True)
def _bypass_consent_gate():
    """Most tests aren't exercising the consent feature itself — bypass the
    require_consent dependency by default so existing conversation-creation
    tests don't all need to record consent first. tests/test_consent.py removes
    this override to exercise the real gate."""
    app.dependency_overrides[require_consent] = lambda: None
    yield
    app.dependency_overrides.pop(require_consent, None)


_ALL_TABLES_SQL = "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"


@pytest.fixture(autouse=True, scope="session")
def _start_session_with_empty_db():
    """Start every pytest session on an empty database, as a fresh process does.

    The in-memory engine is a module global, so when one process runs the suite
    twice (mutmut's stats run, then its clean run), rows from the first session
    (e.g. prompts created with fixed slugs) would make the second one fail with
    409s. A fresh process has no engine yet: nothing to do. Seeded prompts come
    back on the next app lifespan start.
    """
    from app.infra.persistence import db

    if db._engine is not None:
        with db._engine.connect() as conn:
            tables = conn.execute(text(_ALL_TABLES_SQL)).scalars()
            for table in list(tables):
                conn.execute(text(f'DELETE FROM "{table}"'))
            conn.commit()
    yield


@pytest.fixture(autouse=True)
def reset_conversations():
    """Delete all conversations (and cascading messages/runs) between tests, and
    put the prompts back to the seeded set.

    The in-memory DB is shared across all tests via StaticPool. Without this cleanup,
    an active conversation created in one test blocks new-conversation creation in the next
    (only one active conversation is allowed at a time), and a prompt one test creates
    or edits would still be there in the next.
    """
    yield
    try:
        from app.infra.persistence import db
        from app.infra.prompt_seeder import seed_prompts_from_directory
        from app.settings import Settings

        engine = db.get_engine()
        with engine.connect() as conn:
            conn.execute(text("DELETE FROM runs"))
            conn.execute(text("DELETE FROM messages"))
            conn.execute(text("DELETE FROM conversations"))
            conn.execute(text("DELETE FROM prompts"))
            conn.commit()
        with db.SessionLocal() as session:
            seed_prompts_from_directory(Path(Settings().prompts_dir), session)
    except Exception:
        pass  # Engine not yet initialised in very early tests — safe to ignore


@pytest.fixture
def client() -> TestClient:
    """FastAPI test client."""
    return TestClient(app)
