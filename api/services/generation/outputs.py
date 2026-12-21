
"""Persistence of generated resources and their generation-run outputs."""

from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import GenerationRunOutput
from api.models.resources import ResourceVersion
from api.schemas.generation import ExerciseSetContent, RevisionSheetContent
from api.services.generation.queue import lock_generation_run_for_worker
from api.services.generation.sources import GenerationSource
from api.services.resources.versions import (
    create_initial_resource,
    create_next_version,
)


def get_existing_generation_output(
    db: Session,
    *,
    run_id: UUID,
) -> GenerationRunOutput | None:
    """Return an already persisted output for a generation run."""

    return db.get(GenerationRunOutput, run_id)




def persist_generation_output(
    db: Session,
    *,
    run_id: UUID,
    worker_id: str,
    attempt_count: int,
    content: RevisionSheetContent | ExerciseSetContent,
    sources: list[GenerationSource],
    input_tokens: int,
    output_tokens: int,
    estimated_cost_eur: float | None,
) -> GenerationRunOutput:
    """Persist a generated resource and its output atomically.

    The caller owns the transaction and must commit or roll it back.
    """

    run = lock_generation_run_for_worker(
        db,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
    )

    # Idempotency: never create a second resource/version for this run.
    existing_output = db.get(GenerationRunOutput, run.id)

    if existing_output is not None:
        return existing_output

    # Ensure that the content type matches the requested operation.
    if run.operation_type == "revision_sheet":
        if not isinstance(content, RevisionSheetContent):
            raise TypeError(
                "revision_sheet operations require RevisionSheetContent."
            )
    elif run.operation_type == "exercise_set":
        if not isinstance(content, ExerciseSetContent):
            raise TypeError(
                "exercise_set operations require ExerciseSetContent."
            )
    else:
        raise ValueError("Unsupported generation operation type.")

    payload = run.request_payload or {}
    resource_id = payload.get("resource_id")

    if resource_id is not None:
        # Regeneration: create the next version of an existing resource.
        version = create_next_version(
            db,
            resource_id=UUID(str(resource_id)),
            content=content,
            sources=sources,
            created_by_type="ai",
        )
        resource_id = version.resource_id
        resource_version_id = version.id

    else:
        # Initial generation: create the resource and its first draft version.
        scope = payload.get("scope")
        chapter_id_value = payload.get("chapter_id")

        chapter_id = (
            UUID(str(chapter_id_value))
            if chapter_id_value is not None
            else None
        )

        resource = create_initial_resource(
            db,
            content=content,
            sources=sources,
            scope=scope,
            chapter_id=chapter_id,
            created_by_type="ai",
        )

        version = db.scalar(
            select(ResourceVersion)
            .where(ResourceVersion.resource_id == resource.id)
            .order_by(ResourceVersion.version_number.desc())
            .limit(1)
        )

        if version is None:
            raise RuntimeError(
                "Initial resource creation did not produce a version."
            )

        resource_id = resource.id
        resource_version_id = version.id

    output = GenerationRunOutput(
        generation_run_id=run.id,
        resource_id=resource_id,
        resource_version_id=resource_version_id,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_eur=estimated_cost_eur,
    )

    db.add(output)
    db.flush()

    return output
