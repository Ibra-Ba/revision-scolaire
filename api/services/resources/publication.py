
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.curriculum import Subsection
from api.models.resources import Resource, ResourceVersion
from api.schemas.generation import ExerciseSetContent, RevisionSheetContent
from api.services.generation.validators.evidence import (
    validate_exercise_set_evidence,
)


def _get_version_for_publication(
    db: Session,
    resource_version_id: UUID,
) -> tuple[Resource, ResourceVersion]:
    """Lock and retrieve a resource and its version for publication."""

    resource_version = db.get(ResourceVersion, resource_version_id)

    if resource_version is None:
        raise ValueError("Resource version not found.")

    resource = db.scalar(
        select(Resource)
        .where(Resource.id == resource_version.resource_id)
        .with_for_update()
    )

    if resource is None:
        raise ValueError("Resource not found.")

    resource_version = db.scalar(
        select(ResourceVersion)
        .where(ResourceVersion.id == resource_version_id)
        .with_for_update()
    )

    if resource_version is None:
        raise ValueError("Resource version not found.")

    if resource_version.resource_id != resource.id:
        raise ValueError("Resource version association changed.")

    if resource_version.status != "needs_review":
        raise ValueError(
            "Only resource versions awaiting review can be published."
        )

    return resource, resource_version


def _get_validated_source_texts(
    db: Session,
    resource_version: ResourceVersion,
) -> dict[int, str]:
    """Retrieve and revalidate the exact source versions used for generation."""

    subsection_versions = resource_version.subsection_versions

    if not subsection_versions:
        raise ValueError("A resource version must have at least one source.")

    subsection_ids = {item.subsection_id for item in subsection_versions}

    subsections = db.scalars(
        select(Subsection).where(Subsection.id.in_(subsection_ids))
    ).all()

    subsections_by_id = {item.id: item for item in subsections}

    if len(subsections_by_id) != len(subsection_ids):
        raise ValueError("One or more source subsections no longer exist.")

    source_texts: dict[int, str] = {}

    for position, source_version in enumerate(subsection_versions, start=1):
        subsection = subsections_by_id[source_version.subsection_id]

        if subsection.status not in {"approved", "published"}:
            raise ValueError(
                "All source subsections must be approved or published."
            )

        if source_version.validated_at is None:
            raise ValueError("All source versions must be validated.")

        source_text = source_version.source_text

        if not source_text or not source_text.strip():
            raise ValueError("Source text cannot be empty.")

        source_texts[position] = source_text

    return source_texts


def _validate_revision_sheet(
    resource_version: ResourceVersion,
) -> None:
    revision_sheet_version = resource_version.revision_sheet_version

    if revision_sheet_version is None:
        raise ValueError("Revision sheet version data is missing.")

    RevisionSheetContent.model_validate(revision_sheet_version.content)


def _validate_exercise_set(
    resource_version: ResourceVersion,
    source_texts: dict[int, str],
) -> None:
    exercise_set_version = resource_version.exercise_set_version

    if exercise_set_version is None:
        raise ValueError("Exercise set version data is missing.")

    exercises = exercise_set_version.exercises

    content = ExerciseSetContent.model_validate(
        {
            "schema_version": exercise_set_version.schema_version,
            "title": exercise_set_version.title,
            "grade_level": exercise_set_version.grade_level,
            "subject": exercise_set_version.subject,
            "instructions": exercise_set_version.instructions,
            "exercises": [
                {
                    "position": exercise.position,
                    "exercise_type": exercise.exercise_type,
                    "statement": exercise.statement,
                    "points": exercise.points,
                    "choices": exercise.choices,
                    "expected_answer": exercise.expected_answer,
                    "accepted_answers": exercise.accepted_answers or [],
                    "correction": exercise.correction,
                    "explanation": exercise.explanation,
                    "reasoning_type": exercise.reasoning_type,
                    "source_evidence": exercise.source_evidence,
                    "evaluation_criteria": exercise.evaluation_criteria,
                }
                for exercise in exercises
            ],
        }
    )

    validate_exercise_set_evidence(content, source_texts)


def publish_resource_version(
    db: Session,
    *,
    resource_version_id: UUID,
) -> ResourceVersion:
    """Validate and publish a resource version without committing the transaction."""

    resource, resource_version = _get_version_for_publication(
        db,
        resource_version_id,
    )

    latest_version = db.scalar(
        select(ResourceVersion)
        .where(ResourceVersion.resource_id == resource.id)
        .order_by(ResourceVersion.version_number.desc())
        .limit(1)
    )

    if latest_version is None or latest_version.id != resource_version.id:
        raise ValueError("Only the latest resource version can be published.")

    source_texts = _get_validated_source_texts(db, resource_version)

    if resource.resource_type == "revision_sheet":
        _validate_revision_sheet(resource_version)

    elif resource.resource_type == "exercise_set":
        _validate_exercise_set(resource_version, source_texts)

    else:
        raise ValueError("Unsupported resource type.")

    resource_version.status = "published"
    resource.current_version_id = resource_version.id
    resource.version = resource_version.version_number
    resource.status = "published"

    db.flush()

    return resource_version
