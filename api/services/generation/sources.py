
from dataclasses import dataclass
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models.accounts import Child
from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from api.models.monitoring import GenerationRunSubsectionVersion


@dataclass(frozen=True, slots=True)
class GenerationSource:
    subsection_id: UUID
    subsection_version_id: UUID
    position: int
    title: str
    source_text: str
    content_hash: str


@dataclass(frozen=True, slots=True)
class GenerationContext:
    grade_level: str
    subject: str


def get_validated_sources(
    db: Session,
    child_id: UUID,
    subsection_ids: list[UUID],
) -> list[GenerationSource]:
    """Retrieve the latest validated versions of selected subsections."""

    if not subsection_ids:
        raise ValueError("At least one subsection is required.")

    if len(subsection_ids) != len(set(subsection_ids)):
        raise ValueError("Duplicate subsection IDs are not allowed.")

    sources: list[GenerationSource] = []

    for position, subsection_id in enumerate(subsection_ids, start=1):
        subsection = db.scalar(
            select(Subsection)
            .join(Chapter, Subsection.chapter_id == Chapter.id)
            .join(Subject, Chapter.subject_id == Subject.id)
            .where(
                Subsection.id == subsection_id,
                Subject.child_id == child_id,
            )
        )

        if subsection is None:
            raise ValueError(
                f"Subsection not found: {subsection_id}."
            )

        if subsection.status not in {"approved", "published"}:
            raise ValueError(
                f"Subsection is not validated: {subsection_id}."
            )

        version = db.scalar(
            select(SubsectionVersion)
            .where(
                SubsectionVersion.subsection_id == subsection_id
            )
            .order_by(SubsectionVersion.version_number.desc())
            .limit(1)
        )

        if version is None:
            raise ValueError(
                f"No validated version found for subsection: {subsection_id}."
            )
        if version.validated_at is None:
            raise ValueError(
                f"Latest subsection version is not validated: {subsection_id}."
            )

        if not version.source_text or not version.source_text.strip():
            raise ValueError(
                f"Source text is blank for subsection: {subsection_id}."
            )

        sources.append(
            GenerationSource(
                subsection_id=subsection.id,
                subsection_version_id=version.id,
                position=position,
                title=subsection.title,
                source_text=version.source_text,
                content_hash=version.content_hash,
            )
        )

    return sources



def get_generation_run_sources(
    db: Session,
    run_id: UUID,
) -> list[GenerationSource]:
    """Load the exact subsection versions pinned to a generation run."""

    rows = db.execute(
        select(
            GenerationRunSubsectionVersion.position,
            SubsectionVersion,
            Subsection,
        )
        .join(
            SubsectionVersion,
            SubsectionVersion.id
            == GenerationRunSubsectionVersion.subsection_version_id,
        )
        .join(
            Subsection,
            Subsection.id == SubsectionVersion.subsection_id,
        )
        .where(
            GenerationRunSubsectionVersion.generation_run_id == run_id
        )
        .order_by(GenerationRunSubsectionVersion.position)
    ).all()

    if not rows:
        raise ValueError(
            f"No source versions found for generation run: {run_id}."
        )

    return [
        GenerationSource(
            subsection_id=subsection.id,
            subsection_version_id=version.id,
            position=position,
            title=subsection.title,
            source_text=version.source_text,
            content_hash=version.content_hash,
        )
        for position, version, subsection in rows
    ]


def get_generation_run_context(
    db: Session,
    run_id: UUID,
) -> GenerationContext:
    """Retrieve the child's grade level and subject for a generation run."""

    rows = db.execute(
        select(
            Subject.name,
            Child.grade_level,
        )
        .join(Chapter, Chapter.subject_id == Subject.id)
        .join(Subsection, Subsection.chapter_id == Chapter.id)
        .join(
            SubsectionVersion,
            SubsectionVersion.subsection_id == Subsection.id,
        )
        .join(
            GenerationRunSubsectionVersion,
            GenerationRunSubsectionVersion.subsection_version_id
            == SubsectionVersion.id,
        )
        .join(Child, Child.id == Subject.child_id)
        .where(
            GenerationRunSubsectionVersion.generation_run_id == run_id
        )
        .distinct()
    ).all()

    if not rows:
        raise ValueError(
            f"No generation context found for run: {run_id}."
        )

    subjects = {row.name for row in rows}
    grade_levels = {row.grade_level for row in rows}

    if len(subjects) != 1:
        raise ValueError(
            "Generation sources must belong to a single subject."
        )

    if len(grade_levels) != 1:
        raise ValueError(
            "Generation sources must belong to a single child."
        )

    return GenerationContext(
        grade_level=next(iter(grade_levels)),
        subject=next(iter(subjects)),
    )