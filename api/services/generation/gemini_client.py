
"""Asynchronous Gemini client for structured generation."""

from dataclasses import dataclass
from typing import TypeVar

import httpx
from google import genai
from google.genai import errors
from pydantic import BaseModel

from core.config import settings

T = TypeVar("T", bound=BaseModel)


@dataclass(frozen=True, slots=True)
class GeminiUsage:
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True, slots=True)
class GeminiResult:
    content: BaseModel
    usage: GeminiUsage
    interaction_id: str | None


class GeminiGenerationError(Exception):
    """Normalized Gemini generation error."""

    def __init__(
        self,
        *,
        error_code: str,
        message: str,
        retryable: bool,
    ) -> None:
        super().__init__(message)
        self.error_code = error_code
        self.retryable = retryable


def classify_gemini_error(
    error: Exception,
) -> GeminiGenerationError:
    """Normalize Gemini and network errors for worker retry handling."""

    if isinstance(error, errors.ContinuationInterruptedError):
        return GeminiGenerationError(
            error_code="GEMINI_CONTINUATION_INTERRUPTED",
            message=str(error),
            retryable=True,
        )

    if isinstance(error, errors.APIError):
        code = error.code

        if code == 429:
            retryable = True
            error_code = "GEMINI_RATE_LIMIT"
        elif code in (408, 500, 502, 503, 504):
            retryable = True
            error_code = "GEMINI_TEMPORARY_API_ERROR"
        else:
            retryable = False
            error_code = "GEMINI_API_ERROR"

        return GeminiGenerationError(
            error_code=error_code,
            message=error.message or str(error),
            retryable=retryable,
        )

    if isinstance(error, (httpx.TransportError, TimeoutError)):
        return GeminiGenerationError(
            error_code="GEMINI_NETWORK_ERROR",
            message=str(error),
            retryable=True,
        )

    return GeminiGenerationError(
        error_code="GEMINI_UNEXPECTED_ERROR",
        message=str(error),
        retryable=False,
    )



class GeminiClient:
    """Centralized asynchronous client for Gemini structured outputs."""

    def __init__(
        self,
        *,
        api_key: str | None = None,
        model: str | None = None,
        timeout_seconds: float = 120.0,
    ) -> None:
        resolved_api_key = api_key or settings.gemini_api_key

        if not resolved_api_key:
            raise ValueError("GEMINI_API_KEY must be configured.")

        if timeout_seconds <= 0:
            raise ValueError("timeout_seconds must be positive.")

        self.model = model or settings.gemini_model
        self.timeout_seconds = timeout_seconds
        self._client = genai.Client(api_key=resolved_api_key)

    async def generate_structured(
        self,
        *,
        prompt: str,
        response_model: type[T],
    ) -> GeminiResult:
        """Generate and validate a structured JSON response."""

        if not prompt.strip():
            raise ValueError("prompt cannot be blank.")

        interaction = await self._client.aio.interactions.create(
            model=self.model,
            input=prompt,
            response_format={
                "type": "text",
                "mime_type": "application/json",
                "schema": response_model.model_json_schema(),
            },
            timeout=self.timeout_seconds,
        )

        if interaction.status != "completed":
            raise RuntimeError(
                f"Gemini interaction did not complete: "
                f"{interaction.status}"
            )

        if not interaction.output_text:
            raise RuntimeError("Gemini returned an empty response.")

        content = response_model.model_validate_json(
            interaction.output_text
        )

        usage = interaction.usage

        return GeminiResult(
            content=content,
            usage=GeminiUsage(
                input_tokens=(
                    usage.total_input_tokens or 0 if usage else 0
                ),
                output_tokens=(
                    usage.total_output_tokens or 0 if usage else 0
                ),
            ),
            interaction_id=interaction.id,
        )

    async def aclose(self) -> None:
        """Close the asynchronous and synchronous SDK clients."""
        await self._client.aio.aclose()
        self._client.close()