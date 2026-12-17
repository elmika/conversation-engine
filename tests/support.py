"""Shared test values and doubles. Import them from here, never from tests.conftest.

pytest loads tests/conftest.py under its own module name (`conftest`), so
`from tests.conftest import X` loads it a second time: the constants are equal, but each class
exists twice and `isinstance` checks against the other copy fail (#77). This is a plain module, so
it's loaded once and conftest.py and the tests share one copy. A ruff banned-api rule
(pyproject.toml) blocks the conftest import.
"""

from collections.abc import Iterable
from typing import Optional

from app.application.ports import LLMResult, StreamEvent

# Stable user_id used across all HTTP-level tests.
TEST_USER = "test-user"

TEST_ADMIN_TOKEN = "test-admin-token"
ADMIN_HEADERS = {"Authorization": f"Bearer {TEST_ADMIN_TOKEN}"}


class FakeLLM:
    """Test double for LLMPort — never constructs a provider client or hits the network.

    The lifespan builds this instead of OpenAILLMAdapter and AnthropicLLMAdapter
    under test (see _no_real_llm_in_tests in tests/conftest.py), so the suite needs no
    OPENAI_API_KEY or ANTHROPIC_API_KEY and never talks to an external service. Tests that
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
