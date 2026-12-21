"""Generation handler orchestration."""

import asyncio
from collections.abc import Awaitable, Callable
from uuid import UUID

from pydantic import BaseModel

from api.schemas.generation import (
    ExerciseSetContent,
    RevisionSheetContent,
)
from api.services.generation.gemini_client import (
    GeminiClient,
    GeminiResult,
    classify_gemini_error,
)
from api.services.generation.outputs import (
    get_existing_generation_output,
    persist_generation_output,
)
from api.services.generation.prompts.exercise_set import (
    build_exercise_set_prompt,
)
from api.services.generation.prompts.revision_sheet import (
    build_revision_sheet_prompt,
)
from api.services.generation.sources import (
    GenerationContext,
    GenerationSource,
    get_generation_run_context,
    get_generation_run_sources,
)
from core.database import SessionLocal
from worker.contracts import (
    ClaimedGenerationRun,
    GenerationExecutionResult,
)


def _get_existing_result(
    run_id: UUID,
) -> GenerationExecutionResult | None:
    """Return the persisted execution result without calling Gemini."""

    with SessionLocal() as db:
        output = get_existing_generation_output(
            db,
            run_id=run_id,
        )

        if output is None:
            return None

        if output.input_tokens is None or output.output_tokens is None:
            raise RuntimeError(
                "Existing generation output has missing token metrics."
            )

        return GenerationExecutionResult(
            input_tokens=output.input_tokens,
            output_tokens=output.output_tokens,
            estimated_cost_eur=output.estimated_cost_eur,
        )


def _load_generation_context(
    run_id: UUID,
) -> tuple[list[GenerationSource], GenerationContext]:
    """Load pinned sources and their pedagogical context."""

    with SessionLocal() as db:
        sources = get_generation_run_sources(
            db,
            run_id=run_id,
        )

        context = get_generation_run_context(
            db,
            run_id=run_id,
        )

        return sources, context


def _build_prompt(
    *,
    operation_type: str,
    sources: list[GenerationSource],
    context: GenerationContext,
) -> tuple[str, type[BaseModel]]:
    """Build the appropriate prompt and response schema."""

    if operation_type == "revision_sheet":
        return (
            build_revision_sheet_prompt(
                sources=sources,
                grade_level=context.grade_level,
                subject=context.subject,
            ),
            RevisionSheetContent,
        )

    if operation_type == "exercise_set":
        return (
            build_exercise_set_prompt(
                sources=sources,
                grade_level=context.grade_level,
                subject=context.subject,
            ),
            ExerciseSetContent,
        )

    raise ValueError(
        f"Unsupported generation operation: {operation_type}."
    )


async def _generate_content(
    *,
    client: GeminiClient,
    prompt: str,
    response_model: type[BaseModel],
) -> GeminiResult:
    """Generate structured content and normalize provider errors."""

    try:
        return await client.generate_structured(
            prompt=prompt,
            response_model=response_model,
        )
    except Exception as exc:
        raise classify_gemini_error(exc) from exc


def _persist_generation_result(
    *,
    run: ClaimedGenerationRun,
    sources: list[GenerationSource],
    result: GeminiResult,
) -> GenerationExecutionResult:
    """Persist generated content and return the stored usage metrics."""

    with SessionLocal() as db:
        try:
            output = persist_generation_output(
                db,
                run_id=run.id,
                worker_id=run.worker_id,
                attempt_count=run.attempt_count,
                content=result.content,
                sources=sources,
                input_tokens=result.usage.input_tokens,
                output_tokens=result.usage.output_tokens,
                estimated_cost_eur=None,
            )

            db.commit()

            if (
                output.input_tokens is None
                or output.output_tokens is None
            ):
                raise RuntimeError(
                    "Persisted generation output has missing token metrics."
                )

            return GenerationExecutionResult(
                input_tokens=output.input_tokens,
                output_tokens=output.output_tokens,
                estimated_cost_eur=output.estimated_cost_eur,
            )

        except Exception:
            db.rollback()
            raise

def build_generation_handler(
    client: GeminiClient,
) -> Callable[
    [ClaimedGenerationRun],
    Awaitable[GenerationExecutionResult],
]:
    """Build the asynchronous handler for generation runs."""

    async def handle_run(
        run: ClaimedGenerationRun,
    ) -> GenerationExecutionResult:
        # 1. Return an existing output without calling Gemini.
        existing_result = await asyncio.to_thread(
            _get_existing_result,
            run.id,
        )

        if existing_result is not None:
            return existing_result

        # 2. Load the exact pinned sources and pedagogical context.
        sources, context = await asyncio.to_thread(
            _load_generation_context,
            run.id,
        )

        # 3. Select the prompt and its Pydantic response schema.
        prompt, response_model = _build_prompt(
            operation_type=run.operation_type,
            sources=sources,
            context=context,
        )

        # 4. Generate structured content with Gemini.
        result = await _generate_content(
            client=client,
            prompt=prompt,
            response_model=response_model,
        )

        # 5. Persist the resource and return stored metrics.
        return await asyncio.to_thread(
            _persist_generation_result,
            run=run,
            sources=sources,
            result=result,
        )

    return handle_run