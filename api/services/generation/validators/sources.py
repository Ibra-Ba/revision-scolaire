
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from api.services.generation.sources import GenerationSource


def validate_generation_sources(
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
            select(Subsection).where(Subsection.id.in_(subsection_ids))
        ).all()
    )
    subsections_by_id = {subsection.id: subsection for subsection in subsections}

    if len(subsections_by_id) != len(sources):
        raise ValueError("One or more source subsections were not found.")
    if scope == "subsections":
        child_ids = db.scalars(
            select(Subject.child_id)
            .join(Chapter, Chapter.subject_id == Subject.id)
            .join(Subsection, Subsection.chapter_id == Chapter.id)
            .where(Subsection.id.in_(subsection_ids))
            .distinct()
        ).all()
        if len(child_ids) != 1:
            raise ValueError(
                "All source subsections must belong to the same child."
            )

    versions = list(
        db.scalars(
            select(SubsectionVersion).where(
                SubsectionVersion.id.in_(version_ids)
            )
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
        if not version.source_text or not version.source_text.strip():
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