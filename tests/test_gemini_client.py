
"""Tests for the asynchronous Gemini client."""

from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import httpx
import pytest
from google.genai import errors
from pydantic import BaseModel, ValidationError

from api.services.generation.gemini_client import (
    GeminiClient,
    GeminiGenerationError,
    classify_gemini_error,
)


class SampleResponse(BaseModel):
    title: str


def make_interaction(
    *,
    status: str = "completed",
    output_text: str | None = '{"title": "Révision"}',
    input_tokens: int = 100,
    output_tokens: int = 50,
) -> SimpleNamespace:
    return SimpleNamespace(
        status=status,
        output_text=output_text,
        id="interaction-test",
        usage=SimpleNamespace(
            total_input_tokens=input_tokens,
            total_output_tokens=output_tokens,
        ),
    )


def make_client_mock(interaction: SimpleNamespace) -> SimpleNamespace:
    create = AsyncMock(return_value=interaction)
    return SimpleNamespace(
        aio=SimpleNamespace(
            interactions=SimpleNamespace(create=create)
        )
    )


def test_client_requires_api_key(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        "api.services.generation.gemini_client.settings.gemini_api_key",
        None,
    )

    with pytest.raises(ValueError, match="GEMINI_API_KEY"):
        GeminiClient()


def test_client_rejects_non_positive_timeout() -> None:
    with pytest.raises(ValueError, match="timeout_seconds"):
        GeminiClient(api_key="test-key", timeout_seconds=0)


@pytest.mark.parametrize("prompt", ["", " ", "\n"])
def test_generate_structured_rejects_blank_prompt(
    prompt: str,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client = make_client_mock(make_interaction())

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(api_key="test-key")

    import asyncio

    with pytest.raises(ValueError, match="prompt"):
        asyncio.run(
            client.generate_structured(
                prompt=prompt,
                response_model=SampleResponse,
            )
        )


def test_generate_structured_returns_validated_result(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client = make_client_mock(make_interaction())

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(
        api_key="test-key",
        model="gemini-test",
    )

    import asyncio

    result = asyncio.run(
        client.generate_structured(
            prompt="Génère une fiche.",
            response_model=SampleResponse,
        )
    )

    assert result.content == SampleResponse(title="Révision")
    assert result.usage.input_tokens == 100
    assert result.usage.output_tokens == 50
    assert result.interaction_id == "interaction-test"

    mock_client.aio.interactions.create.assert_awaited_once()

    call_kwargs = (
        mock_client.aio.interactions.create.await_args.kwargs
    )
    assert call_kwargs["model"] == "gemini-test"
    assert call_kwargs["response_format"]["type"] == "text"
    assert call_kwargs["response_format"]["mime_type"] == "application/json"
    assert call_kwargs["response_format"]["schema"] == (
        SampleResponse.model_json_schema()
    )


def test_generate_structured_rejects_incomplete_interaction(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client = make_client_mock(
        make_interaction(status="incomplete")
    )

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(api_key="test-key")

    import asyncio

    with pytest.raises(RuntimeError, match="did not complete"):
        asyncio.run(
            client.generate_structured(
                prompt="Génère une fiche.",
                response_model=SampleResponse,
            )
        )


def test_generate_structured_rejects_empty_response(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client = make_client_mock(
        make_interaction(output_text=None)
    )

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(api_key="test-key")

    import asyncio

    with pytest.raises(RuntimeError, match="empty response"):
        asyncio.run(
            client.generate_structured(
                prompt="Génère une fiche.",
                response_model=SampleResponse,
            )
        )


def test_generate_structured_rejects_invalid_json(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    mock_client = make_client_mock(
        make_interaction(output_text='{"unexpected": true}')
    )

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(api_key="test-key")

    import asyncio

    with pytest.raises(ValidationError):
        asyncio.run(
            client.generate_structured(
                prompt="Génère une fiche.",
                response_model=SampleResponse,
            )
        )


def test_client_aclose_closes_sdk_clients(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import asyncio

    async_close = AsyncMock()
    sync_close = Mock()

    mock_client = SimpleNamespace(
        aio=SimpleNamespace(aclose=async_close),
        close=sync_close,
    )

    monkeypatch.setattr(
        "api.services.generation.gemini_client.genai.Client",
        lambda **kwargs: mock_client,
    )

    client = GeminiClient(api_key="test-key")

    asyncio.run(client.aclose())

    async_close.assert_awaited_once()
    sync_close.assert_called_once()


@pytest.mark.parametrize(
    ("error", "expected_code", "expected_retryable"),
    [
        (
            httpx.ConnectError("Connection refused"),
            "GEMINI_NETWORK_ERROR",
            True,
        ),
        (
            httpx.TimeoutException("Request timed out"),
            "GEMINI_NETWORK_ERROR",
            True,
        ),
        (
            TimeoutError("Operation timed out"),
            "GEMINI_NETWORK_ERROR",
            True,
        ),
        (
            ValueError("Unexpected failure"),
            "GEMINI_UNEXPECTED_ERROR",
            False,
        ),
    ],
)
def test_classify_gemini_error(
    error: Exception,
    expected_code: str,
    expected_retryable: bool,
) -> None:
    result = classify_gemini_error(error)

    assert isinstance(result, GeminiGenerationError)
    assert result.error_code == expected_code
    assert result.retryable is expected_retryable
    assert str(result) == str(error)


@pytest.mark.parametrize(
    ("code", "expected_code", "expected_retryable"),
    [
        (429, "GEMINI_RATE_LIMIT", True),
        (408, "GEMINI_TEMPORARY_API_ERROR", True),
        (500, "GEMINI_TEMPORARY_API_ERROR", True),
        (502, "GEMINI_TEMPORARY_API_ERROR", True),
        (503, "GEMINI_TEMPORARY_API_ERROR", True),
        (504, "GEMINI_TEMPORARY_API_ERROR", True),
        (400, "GEMINI_API_ERROR", False),
        (401, "GEMINI_API_ERROR", False),
        (403, "GEMINI_API_ERROR", False),
        (404, "GEMINI_API_ERROR", False),
    ],
)
def test_classify_gemini_api_error(
    code: int,
    expected_code: str,
    expected_retryable: bool,
) -> None:
    error = errors.APIError(
        code=code,
        response_json={"message": "Gemini API failure"},
    )

    result = classify_gemini_error(error)

    assert result.error_code == expected_code
    assert result.retryable is expected_retryable
    assert isinstance(result, GeminiGenerationError)


def test_classify_continuation_interrupted_error() -> None:
    error = errors.ContinuationInterruptedError(
        "Continuation interrupted"
    )

    result = classify_gemini_error(error)

    assert result.error_code == "GEMINI_CONTINUATION_INTERRUPTED"
    assert result.retryable is True
    assert isinstance(result, GeminiGenerationError)