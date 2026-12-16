
from uuid import UUID

from sqlalchemy.orm import Session

from api.models import GenerationRun, GenerationRunSubsectionVersion
from api.models.resources import Resource, ResourceVersion, RevisionSheetVersion
from api.services.generation.sources import GenerationSource
from api.services.generation.validators.sources import (
    validate_generation_sources,
)

ALLOWED_OPERATIONS = {"revision_sheet", "exercise_set"}
ALLOWED_SCOPES = {"chapter", "subsections"}

COMMON_PAYLOAD_KEYS = {
    "scope",
    "chapter_id",
    "resource_id",
    "revision_sheet_version_id",
}


def _parse_uuid(value: object, field_name: str) -> UUID:
    """Parse a UUID from a payload string."""

    if not isinstance(value, str):
        raise TypeError(f"{field_name} must be a UUID string.")

    try:
        return UUID(value)
    except ValueError as exc:
        raise ValueError(f"{field_name} must be a valid UUID.") from exc



def _validate_request_payload(
    db: Session,
    operation_type: str,
    payload: dict | None,
    sources: list[GenerationSource],
) -> dict:
    """Validate generation parameters, sources and referenced resources."""

    if payload is None:
        payload = {}

    if not isinstance(payload, dict):
        raise TypeError("Request payload must be a dictionary.")

    unknown_keys = set(payload) - COMMON_PAYLOAD_KEYS
    if unknown_keys:
        raise ValueError(
            f"Unknown request payload keys: {', '.join(sorted(unknown_keys))}."
        )

    validated = dict(payload)

    if operation_type not in ALLOWED_OPERATIONS:
        raise ValueError("Unsupported generation operation type.")

    resource_id = None

    if "resource_id" in validated:
        resource_id = _parse_uuid(validated["resource_id"], "resource_id")

        resource = db.get(Resource, resource_id)
        if resource is None:
            raise ValueError("Resource not found.")

        if resource.resource_type != operation_type:
            raise ValueError("Resource type does not match operation type.")

        if "scope" in validated or "chapter_id" in validated:
            raise ValueError(
                "Scope and chapter_id must not be supplied for regeneration."
            )

        validate_generation_sources(
            db,
            sources,
            resource.scope,
            resource.chapter_id,
        )

        if resource.scope == "subsections":
            expected_ids = {item.id for item in resource.subsections}
            actual_ids = {source.subsection_id for source in sources}

            if expected_ids != actual_ids:
                raise ValueError(
                    "New sources must preserve the resource subsection scope."
                )

    else:
        scope = validated.get("scope")

        if scope not in ALLOWED_SCOPES:
            raise ValueError("A valid resource scope is required.")

        chapter_id = None

        if scope == "chapter":
            if "chapter_id" not in validated:
                raise ValueError("Chapter scope requires a chapter ID.")

            chapter_id = _parse_uuid(validated["chapter_id"], "chapter_id")
            validated["chapter_id"] = str(chapter_id)

        elif "chapter_id" in validated:
            raise ValueError(
                "Subsections scope cannot have a chapter ID."
            )

        validate_generation_sources(
            db,
            sources,
            scope,
            chapter_id,
        )

    revision_sheet_version_id = None

    if operation_type == "exercise_set":
        if "revision_sheet_version_id" not in validated:
            raise ValueError(
                "Exercise set generation requires a revision sheet version."
            )

        revision_sheet_version_id = _parse_uuid(
            validated["revision_sheet_version_id"],
            "revision_sheet_version_id",
        )

        sheet_version = db.get(
            RevisionSheetVersion,
            revision_sheet_version_id,
        )
        if sheet_version is None:
            raise ValueError("Revision sheet version not found.")

        resource_version = db.get(
            ResourceVersion,
            revision_sheet_version_id,
        )
        if resource_version is None:
            raise ValueError("Revision sheet resource version not found.")

        sheet_resource = db.get(Resource, resource_version.resource_id)

        if (
            sheet_resource is None
            or sheet_resource.resource_type != "revision_sheet"
            or sheet_resource.status != "published"
            or resource_version.status != "published"
        ):
            raise ValueError(
                "Exercise generation requires a published revision sheet."
            )

        expected_version_ids = {
            version.id for version in resource_version.subsection_versions
        }
        actual_version_ids = {
            source.subsection_version_id for source in sources
        }

        if expected_version_ids != actual_version_ids:
            raise ValueError(
                "Exercise sources must match the published revision sheet sources."
            )

    elif "revision_sheet_version_id" in validated:
        raise ValueError(
            "Revision sheet version is only valid for exercise set generation."
        )

    if resource_id is not None:
        validated["resource_id"] = str(resource_id)

    if revision_sheet_version_id is not None:
        validated["revision_sheet_version_id"] = str(
            revision_sheet_version_id
        )

    return validated


def create_generation_run(
    db: Session,
    sources: list[GenerationSource],
    operation_type: str,
    request_payload: dict | None = None,
) -> GenerationRun:
    """Create a queued generation run and associate its source versions."""

    if not sources:
        raise ValueError("At least one generation source is required.")

    if not isinstance(operation_type, str):
        raise TypeError("Operation type must be a string.")

    if not operation_type.strip():
        raise ValueError("Operation type cannot be blank.")

    if operation_type not in ALLOWED_OPERATIONS:
        raise ValueError("Unsupported generation operation type.")

    validated_payload = _validate_request_payload(
    db,
    operation_type,
    request_payload,
    sources,
    )

    subsection_ids = {source.subsection_id for source in sources}

    run = GenerationRun(
        subsection_id=(
            next(iter(subsection_ids)) if len(subsection_ids) == 1 else None
        ),
        operation_type=operation_type,
        request_payload=validated_payload,
        status="queued",
    )
    db.add(run)
    db.flush()

    associations = [
        GenerationRunSubsectionVersion(
            generation_run_id=run.id,
            subsection_version_id=source.subsection_version_id,
            position=source.position,
        )
        for source in sources
    ]

    db.add_all(associations)
    db.flush()

    return run
