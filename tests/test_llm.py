"""Tests for OpenAI LLM adapter (retry + error mapping)."""

from unittest.mock import MagicMock, patch

import pytest
from fastapi import HTTPException
from openai import APIConnectionError, APITimeoutError, BadRequestError, RateLimitError

from app.infra.llm_openai import OpenAILLMAdapter, _map_openai_error
from app.settings import Settings


def test_adapter_retries_on_rate_limit_then_succeeds() -> None:
    """complete() retries on RateLimitError and returns result on second attempt."""
    from openai import RateLimitError

    # Mock response that _extract_output_text can read.
    block = MagicMock(type="output_text", text="ok")
    item = MagicMock(type="message", content=[block])
    mock_response = MagicMock(output=[item], model="gpt-4.1-mini")

    rate_limit = RateLimitError("rate limit", response=MagicMock(), body=MagicMock())
    mock_create = MagicMock(side_effect=[rate_limit, mock_response])

    settings = Settings(max_retries=2, retry_backoff_s=0.01)
    with patch("app.infra.llm_openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.responses.create = mock_create
        mock_openai_class.return_value = mock_client

        adapter = OpenAILLMAdapter(settings)
        result = adapter.complete("instructions", [{"role": "user", "content": "hi"}])

    assert result["text"] == "ok"
    assert mock_create.call_count == 2


def test_adapter_builds_responses_input_payload_shape() -> None:
    """
    complete() should build Responses API input with role-based content types.

    - User/system messages: content type "input_text" (first turn and user
      turns in history).
    - Assistant messages: content type "output_text" (model output in history).
    This snapshot catches regressions without calling the live API.
    """
    block = MagicMock(type="output_text", text="ok")
    item = MagicMock(type="message", content=[block])
    mock_response = MagicMock(output=[item], model="gpt-4.1-mini")

    settings = Settings(max_retries=0, retry_backoff_s=0.0)
    with patch("app.infra.llm_openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.responses.create.return_value = mock_response
        mock_openai_class.return_value = mock_client

        adapter = OpenAILLMAdapter(settings)
        adapter.complete(
            "instructions",
            [
                {"role": "user", "content": "Hi"},
                {"role": "assistant", "content": "Hello!"},
                {"role": "user", "content": "Bye"},
            ],
        )

    kwargs = mock_client.responses.create.call_args.kwargs
    input_items = kwargs["input"]
    assert len(input_items) == 3

    # User message: input_text (first turn).
    assert input_items[0]["role"] == "user"
    assert input_items[0]["content"][0]["type"] == "input_text"
    assert input_items[0]["content"][0]["text"] == "Hi"

    # Assistant message: output_text (history).
    assert input_items[1]["role"] == "assistant"
    assert input_items[1]["content"][0]["type"] == "output_text"
    assert input_items[1]["content"][0]["text"] == "Hello!"

    # User message again: input_text.
    assert input_items[2]["role"] == "user"
    assert input_items[2]["content"][0]["type"] == "input_text"
    assert input_items[2]["content"][0]["text"] == "Bye"


def _make_adapter_with_exception(exc: Exception) -> OpenAILLMAdapter:
    """Create an adapter whose client always raises the given exception."""
    settings = Settings(max_retries=0, retry_backoff_s=0.0)
    with patch("app.infra.llm_openai.OpenAI") as mock_openai_class:
        mock_client = MagicMock()
        mock_client.responses.create.side_effect = exc
        mock_openai_class.return_value = mock_client
        return OpenAILLMAdapter(settings)


@pytest.mark.parametrize(
    ("exc", "expected_status"),
    [
        (RateLimitError("rate limit", response=MagicMock(), body=MagicMock()), 429),
        # For these HTTPX-based errors, a simple message argument is enough; we
        # don't need to construct a real httpx.Request instance for the test.
        (APITimeoutError("timeout"), 504),
        # APIConnectionError in the current SDK version requires a keyword-only
        # `request` argument; we can satisfy it with a simple MagicMock.
        (APIConnectionError(request=MagicMock()), 502),
        # Non-retryable invalid request from OpenAI (e.g. bad input payload).
        # We expect this to be surfaced as a 502 "Upstream OpenAI API error."
        # via _map_openai_error(), not as an unhandled 500.
        (
            BadRequestError(
                "bad request",
                response=MagicMock(),
                body={"error": {"message": "invalid", "type": "invalid_request_error"}},
            ),
            502,
        ),
    ],
)
def test_adapter_maps_openai_errors_to_http_exception(exc: Exception, expected_status: int) -> None:
    adapter = _make_adapter_with_exception(exc)
    with pytest.raises(HTTPException) as ctx:
        adapter.complete("instructions", [{"role": "user", "content": "hi"}])
    assert ctx.value.status_code == expected_status


def test_unknown_error_maps_to_502() -> None:
    """An error outside the OpenAI SDK's own types still becomes a 502, not a crash."""
    assert _map_openai_error(Exception("unexpected")).status_code == 502
