import asyncio
from uuid import uuid4

import pytest

from api.services.generation.gemini_client import GeminiGenerationError
from worker.contracts import (
    ClaimedGenerationRun,
    GenerationExecutionResult,
)
from worker.handlers import generation


def test_handler_returns_existing_result_without_calling_gemini(
    monkeypatch,
) -> None:
    run = ClaimedGenerationRun(
        id=uuid4(),
        worker_id="worker-test",
        attempt_count=1,
        operation_type="revision_sheet",
        request_payload={"scope": "subsections"},
    )

    expected_result = GenerationExecutionResult(
        input_tokens=100,
        output_tokens=200,
        estimated_cost_eur=None,
    )

    monkeypatch.setattr(
        generation,
        "_get_existing_result",
        lambda run_id: expected_result,
    )

    def unexpected_call(*args, **kwargs):
        raise AssertionError(
            "The generation pipeline must not run when output exists."
        )

    monkeypatch.setattr(
        generation,
        "_load_generation_context",
        unexpected_call,
    )

    handler = generation.build_generation_handler(client=object())

    result = asyncio.run(handler(run))

    assert result == expected_result


def test_handler_executes_generation_pipeline(monkeypatch) -> None:
    run = ClaimedGenerationRun(
        id=uuid4(),
        worker_id="worker-test",
        attempt_count=1,
        operation_type="revision_sheet",
        request_payload={"scope": "subsections"},
    )

    sources = [object()]
    context = object()
    response_model = object()
    gemini_result = object()

    expected_result = GenerationExecutionResult(
        input_tokens=150,
        output_tokens=300,
        estimated_cost_eur=None,
    )

    calls = []

    monkeypatch.setattr(
        generation,
        "_get_existing_result",
        lambda run_id: None,
    )

    def load_context(run_id):
        calls.append("load_context")
        assert run_id == run.id
        return sources, context

    monkeypatch.setattr(
        generation,
        "_load_generation_context",
        load_context,
    )

    def build_prompt(**kwargs):
        calls.append("build_prompt")
        assert kwargs["operation_type"] == "revision_sheet"
        assert kwargs["sources"] == sources
        assert kwargs["context"] is context
        return "Test prompt", response_model

    monkeypatch.setattr(
        generation,
        "_build_prompt",
        build_prompt,
    )

    async def generate_content(**kwargs):
        calls.append("generate_content")
        assert kwargs["client"] is client
        assert kwargs["prompt"] == "Test prompt"
        assert kwargs["response_model"] is response_model
        return gemini_result

    monkeypatch.setattr(
        generation,
        "_generate_content",
        generate_content,
    )

    def persist_result(**kwargs):
        calls.append("persist_result")
        assert kwargs["run"] == run
        assert kwargs["sources"] == sources
        assert kwargs["result"] is gemini_result
        return expected_result

    monkeypatch.setattr(
        generation,
        "_persist_generation_result",
        persist_result,
    )

    client = object()
    handler = generation.build_generation_handler(client=client)

    result = asyncio.run(handler(run))

    assert result == expected_result
    assert calls == [
        "load_context",
        "build_prompt",
        "generate_content",
        "persist_result",
    ]





def test_handler_propagates_retryable_gemini_error(monkeypatch) -> None:
    run = ClaimedGenerationRun(
        id=uuid4(),
        worker_id="worker-test",
        attempt_count=1,
        operation_type="revision_sheet",
        request_payload={"scope": "subsections"},
    )

    monkeypatch.setattr(
        generation,
        "_get_existing_result",
        lambda run_id: None,
    )

    monkeypatch.setattr(
        generation,
        "_load_generation_context",
        lambda run_id: ([object()], object()),
    )

    monkeypatch.setattr(
        generation,
        "_build_prompt",
        lambda **kwargs: ("Test prompt", object()),
    )

    async def fail_generation(**kwargs):
        raise GeminiGenerationError(
            error_code="GEMINI_RATE_LIMIT",
            message="Rate limit exceeded.",
            retryable=True,
        )

    monkeypatch.setattr(
        generation,
        "_generate_content",
        fail_generation,
    )

    handler = generation.build_generation_handler(client=object())

    with pytest.raises(GeminiGenerationError) as exc_info:
        asyncio.run(handler(run))

    assert exc_info.value.error_code == "GEMINI_RATE_LIMIT"
    assert exc_info.value.retryable is True