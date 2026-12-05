
import json
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.curriculum import Chapter, Subsection, SubsectionVersion
from api.models.resources import (
    Exercise,
    ExerciseSet,
    ExerciseSetVersion,
    Resource,
    ResourceVersion,
    RevisionSheet,
    RevisionSheetVersion,
    resource_version_subsection_versions,
)
from api.schemas.generation import ExerciseSetContent, RevisionSheetContent
from api.services.generation.sources import GenerationSource


def _validate_sources(
    db: Session,
    sources: list[GenerationSource],
    scope: str,
    chapter_id: UUID | None,
) -> list[Subsection]:
    """Validate source versions and their compatibility with the resource scope."""

    if not sources:
        raise ValueError("At least one generation source is required.")

    if scope not in {"chapter", "subsections"}:
        raise ValueError("Invalid resource scope.")

    if scope == "chapter" and chapter_id is None:
        raise ValueError("Chapter scope requires a chapter ID.")

    if scope == "subsections" and chapter_id is not None:
        raise ValueError("Subsections scope cannot have a chapter ID.")

    subsection_ids = [source.subsection_id for source in sources]
    version_ids = [source.subsection_version_id for source in sources]
    positions = [source.position for source in sources]

    if len(subsection_ids) != len(set(subsection_ids)):
        raise ValueError("Duplicate subsection IDs are not allowed.")

    if len(version_ids) != len(set(version_ids)):
        raise ValueError("Duplicate subsection version IDs are not allowed.")

    if sorted(positions) != list(range(1, len(sources) + 1)):
        raise ValueError("Source positions must be consecutive, starting at 1.")

    if scope == "chapter" and db.get(Chapter, chapter_id) is None:
        raise ValueError("Chapter not found.")

    subsections = list(
        db.scalars(
            select(Subsection)
            .where(Subsection.id.in_(subsection_ids))
        ).all()
    )
    subsections_by_id = {subsection.id: subsection for subsection in subsections}

    if len(subsections_by_id) != len(sources):
        raise ValueError("One or more source subsections were not found.")

    versions = list(
        db.scalars(
            select(SubsectionVersion)
            .where(SubsectionVersion.id.in_(version_ids))
        ).all()
    )
    versions_by_id = {version.id: version for version in versions}

    if len(versions_by_id) != len(sources):
        raise ValueError("One or more source versions were not found.")

    for source in sources:
        subsection = subsections_by_id[source.subsection_id]
        version = versions_by_id[source.subsection_version_id]

        if version.subsection_id != subsection.id:
            raise ValueError("Source version does not belong to its subsection.")

        if subsection.status not in {"approved", "published"}:
            raise ValueError("Source subsection is not validated.")

        if version.validated_at is None:
            raise ValueError("Source subsection version is not validated.")

        if not version.source_text.strip():
            raise ValueError("Source text cannot be blank.")

        if (
            source.title != subsection.title
            or source.source_text != version.source_text
            or source.content_hash != version.content_hash
        ):
            raise ValueError("Generation source does not match the stored source.")

        if scope == "chapter" and subsection.chapter_id != chapter_id:
            raise ValueError("All sources must belong to the specified chapter.")

    return sorted(subsections, key=lambda subsection: subsection_ids.index(subsection.id))


def create_initial_resource(
    db: Session,
    *,
    content: RevisionSheetContent | ExerciseSetContent,
    sources: list[GenerationSource],
    scope: str,
    chapter_id: UUID | None = None,
    created_by_type: str | None = None,
) -> Resource:
    """Create a resource and its first draft version in the current transaction."""

    subsections = _validate_sources(db, sources, scope, chapter_id)

    if isinstance(content, RevisionSheetContent):
        resource = RevisionSheet(
            scope=scope,
            chapter_id=chapter_id,
            version=1,
            status="draft",
            created_by_type=created_by_type,
            title=content.title,
            content=json.dumps(
                content.model_dump(mode="json"),
                ensure_ascii=False,
            ),
        )
    elif isinstance(content, ExerciseSetContent):
        resource = ExerciseSet(
        scope=scope,
        chapter_id=chapter_id,
        version=1,
        status="draft",
        created_by_type=created_by_type,
        title=content.title,
        instructions=content.instructions,
        )
    else:
        raise TypeError("Unsupported resource content type.")

    if scope == "subsections":
        resource.subsections = subsections

    db.add(resource)
    db.flush()

    resource_version = ResourceVersion(
        resource_id=resource.id,
        version_number=1,
        status="draft",
        created_by_type=created_by_type,
    )
    db.add(resource_version)
    db.flush()

    db.execute(
        resource_version_subsection_versions.insert(),
        [
            {
                "resource_version_id": resource_version.id,
                "subsection_version_id": source.subsection_version_id,
                "position": source.position,
            }
            for source in sources
        ],
    )

    if isinstance(content, RevisionSheetContent):
        version_content = RevisionSheetVersion(
            resource_version_id=resource_version.id,
            title=content.title,
            content=content.model_dump(mode="json"),
            schema_version=content.schema_version,
        )
        db.add(version_content)

    else:
        exercise_set_version = ExerciseSetVersion(
        resource_id=resource.id,
        resource_version_id=resource_version.id,
        title=content.title,
        instructions=content.instructions,
        grade_level=content.grade_level,
        subject=content.subject,
        schema_version=content.schema_version,
        )
        db.add(exercise_set_version)
        db.flush()

        exercises = [
            Exercise(
                exercise_set_id=resource.id,
                exercise_set_version_id=resource_version.id,
                position=exercise.position,
                exercise_type=exercise.exercise_type,
                statement=exercise.statement,
                expected_answer=exercise.expected_answer,
                accepted_answers=exercise.accepted_answers,
                choices=exercise.choices,
                source_evidence=[
                    evidence.model_dump(mode="json")
                    for evidence in exercise.source_evidence
                ],
                evaluation_criteria=(
                    [
                        criterion.model_dump(mode="json")
                        for criterion in exercise.evaluation_criteria
                    ]
                    if exercise.evaluation_criteria is not None
                    else None
                ),
                reasoning_type=exercise.reasoning_type,
                correction=exercise.correction,
                explanation=exercise.explanation,
                points=exercise.points,
            )
            for exercise in content.exercises
        ]
        db.add_all(exercises)

    db.flush()

    return resource



def create_next_version(
    db: Session,
    *,
    resource_id: UUID,
    content: RevisionSheetContent | ExerciseSetContent,
    sources: list[GenerationSource],
    created_by_type: str | None = None,
) -> ResourceVersion:
    """Create a new draft version without modifying previous versions."""

    resource = db.scalar(
        select(Resource)
        .where(Resource.id == resource_id)
        .with_for_update()
    )

    if resource is None:
        raise ValueError("Resource not found.")

    if isinstance(resource, RevisionSheet):
        if not isinstance(content, RevisionSheetContent):
            raise TypeError("Revision sheet requires RevisionSheetContent.")

    elif isinstance(resource, ExerciseSet):
        if not isinstance(content, ExerciseSetContent):
            raise TypeError("Exercise set requires ExerciseSetContent.")

    else:
        raise TypeError("Unsupported resource type.")

    subsections = _validate_sources(
        db,
        sources,
        resource.scope,
        resource.chapter_id,
    )

    if resource.scope == "subsections":
        existing_subsection_ids = {
            subsection.id for subsection in resource.subsections
        }
        new_subsection_ids = {
            subsection.id for subsection in subsections
        }

        if existing_subsection_ids != new_subsection_ids:
            raise ValueError(
                "New sources must preserve the resource subsection scope."
            )

    latest_version = db.scalar(
        select(ResourceVersion)
        .where(ResourceVersion.resource_id == resource.id)
        .order_by(ResourceVersion.version_number.desc())
        .limit(1)
    )

    if latest_version is None:
        raise ValueError("Resource has no existing version.")

    next_version_number = latest_version.version_number + 1

    resource_version = ResourceVersion(
        resource_id=resource.id,
        version_number=next_version_number,
        status="draft",
        created_by_type=created_by_type,
    )
    db.add(resource_version)
    db.flush()

    db.execute(
        resource_version_subsection_versions.insert(),
        [
            {
                "resource_version_id": resource_version.id,
                "subsection_version_id": source.subsection_version_id,
                "position": source.position,
            }
            for source in sources
        ],
    )

    if isinstance(content, RevisionSheetContent):
        resource.title = content.title
        resource.content = json.dumps(
            content.model_dump(mode="json"),
            ensure_ascii=False,
        )

        db.add(
            RevisionSheetVersion(
                resource_version_id=resource_version.id,
                title=content.title,
                content=content.model_dump(mode="json"),
                schema_version=content.schema_version,
            )
        )

    else:
        resource.title = content.title
        resource.instructions = content.instructions

        db.add(
            ExerciseSetVersion(
                resource_id=resource.id,
                resource_version_id=resource_version.id,
                title=content.title,
                instructions=content.instructions,
                grade_level=content.grade_level,
                subject=content.subject,
                schema_version=content.schema_version,
            )
        )
        db.flush()

        db.add_all(
            [
                Exercise(
                    exercise_set_id=resource.id,
                    exercise_set_version_id=resource_version.id,
                    position=exercise.position,
                    exercise_type=exercise.exercise_type,
                    statement=exercise.statement,
                    expected_answer=exercise.expected_answer,
                    accepted_answers=exercise.accepted_answers,
                    choices=exercise.choices,
                    source_evidence=[
                        evidence.model_dump(mode="json")
                        for evidence in exercise.source_evidence
                    ],
                    evaluation_criteria=(
                        [
                            criterion.model_dump(mode="json")
                            for criterion in exercise.evaluation_criteria
                        ]
                        if exercise.evaluation_criteria is not None
                        else None
                    ),
                    reasoning_type=exercise.reasoning_type,
                    correction=exercise.correction,
                    explanation=exercise.explanation,
                    points=exercise.points,
                )
                for exercise in content.exercises
            ]
        )

    # Legacy fields mirror the latest version.
    resource.version = next_version_number
    resource.status = "draft"

    db.flush()

    return resource_version
