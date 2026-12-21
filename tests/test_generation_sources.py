
import hashlib
from datetime import UTC, datetime
from uuid import UUID

import pytest
from sqlalchemy.orm import Session

from api.models import AdultUser, Child
from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from api.services.generation.runs import create_generation_run
from api.services.generation.sources import (
    GenerationSource,
    get_generation_run_context,
    get_generation_run_sources,
    get_validated_sources,
)
from core.security import hash_password


@pytest.fixture
def source_adult(db_session: Session) -> AdultUser:
    adult = AdultUser(
        username="generation_sources_adult",
        password_hash=hash_password("AdultPassword123"),
        is_active=True,
    )
    db_session.add(adult)
    db_session.flush()
    return adult


@pytest.fixture
def source_child(
    db_session: Session,
    source_adult: AdultUser,
) -> Child:
    child = Child(
        adult_user_id=source_adult.id,
        first_name="GenerationSourcesChild",
        password_hash=hash_password("ChildPassword123"),
        grade_level="6e",
        is_active=True,
    )
    db_session.add(child)
    db_session.flush()
    return child


@pytest.fixture
def source_subsections(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
) -> list[Subsection]:
    subject = Subject(
        child_id=source_child.id,
        name="Mathématiques",
        position=1,
    )
    db_session.add(subject)
    db_session.flush()

    chapter = Chapter(
        subject_id=subject.id,
        title="Les fractions",
        position=1,
    )
    db_session.add(chapter)
    db_session.flush()

    subsections = [
        Subsection(
            chapter_id=chapter.id,
            title="Comparer des fractions",
            position=1,
            source_text="Une moitié est supérieure à un quart.",
            status="approved",
            validated_by=source_adult.id,
            validator_type="adult",
            validated_at=datetime.now(UTC),
        ),
        Subsection(
            chapter_id=chapter.id,
            title="Additionner des fractions",
            position=2,
            source_text="Pour additionner deux fractions, on utilise un dénominateur commun.",
            status="approved",
            validated_by=source_adult.id,
            validator_type="adult",
            validated_at=datetime.now(UTC),
        ),
    ]
    db_session.add_all(subsections)
    db_session.flush()

    return subsections


def add_version(
    db_session: Session,
    subsection: Subsection,
    adult: AdultUser,
    version_number: int,
    source_text: str,
) -> SubsectionVersion:
    version = SubsectionVersion(
        subsection_id=subsection.id,
        version_number=version_number,
        source_text=source_text,
        content_hash=hashlib.sha256(
            source_text.encode("utf-8")
        ).hexdigest(),
        validated_by=adult.id,
        validator_type="adult",
        validated_at=datetime.now(UTC),
    )
    db_session.add(version)
    db_session.flush()
    return version


def test_get_validated_sources_preserves_requested_order(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    first, second = source_subsections

    add_version(
        db_session, first, source_adult, 1, first.source_text
    )
    add_version(
        db_session, second, source_adult, 1, second.source_text
    )

    result = get_validated_sources(
        db_session,
        source_child.id,
        [second.id, first.id],
    )

    assert [source.subsection_id for source in result] == [
        second.id,
        first.id,
    ]
    assert [source.position for source in result] == [1, 2]
    assert result[0].source_text == second.source_text
    assert result[1].source_text == first.source_text


def test_get_validated_sources_selects_latest_version(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]

    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        "Ancien contenu.",
    )
    latest_text = "Contenu validé le plus récent."
    add_version(
        db_session,
        subsection,
        source_adult,
        2,
        latest_text,
    )

    result = get_validated_sources(
        db_session,
        source_child.id,
        [subsection.id],
    )

    assert len(result) == 1
    assert result[0].source_text == latest_text
    assert result[0].subsection_version_id is not None



def test_get_validated_sources_rejects_empty_ids(
    db_session: Session,
    source_child: Child,
) -> None:
    with pytest.raises(ValueError, match="At least one subsection"):
        get_validated_sources(db_session, source_child.id, [])


def test_get_validated_sources_rejects_duplicate_ids(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]
    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        subsection.source_text,
    )

    with pytest.raises(ValueError, match="Duplicate"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id, subsection.id],
        )


def test_get_validated_sources_rejects_unknown_subsection(
    db_session: Session,
    source_child: Child,
) -> None:
    unknown_id = UUID("00000000-0000-0000-0000-000000000001")

    with pytest.raises(ValueError, match="not found"):
        get_validated_sources(
            db_session,
            source_child.id,
            [unknown_id],
        )


def test_get_validated_sources_rejects_draft_subsection(
    db_session: Session,
    source_child: Child,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]
    subsection.status = "draft"
    db_session.flush()

    with pytest.raises(ValueError, match="not validated"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id],
        )


def test_get_validated_sources_rejects_missing_version(
    db_session: Session,
    source_child: Child,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]

    with pytest.raises(ValueError, match="version"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id],
        )


def test_get_validated_sources_rejects_blank_source_text(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]
    subsection.source_text = "   "
    db_session.flush()

    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        "   ",
    )

    with pytest.raises(ValueError, match="blank"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id],
        )



def test_get_validated_sources_rejects_another_child_subsection(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
) -> None:
    other_adult = AdultUser(
        username="generation_sources_other_adult",
        password_hash=hash_password("OtherPassword123"),
        is_active=True,
    )
    db_session.add(other_adult)
    db_session.flush()

    other_child = Child(
        adult_user_id=other_adult.id,
        first_name="OtherGenerationSourcesChild",
        password_hash=hash_password("OtherPassword123"),
        grade_level="CM2",
        is_active=True,
    )
    db_session.add(other_child)
    db_session.flush()

    subject = Subject(
        child_id=other_child.id,
        name="Français",
        position=1,
    )
    db_session.add(subject)
    db_session.flush()

    chapter = Chapter(
        subject_id=subject.id,
        title="Grammaire",
        position=1,
    )
    db_session.add(chapter)
    db_session.flush()

    subsection = Subsection(
        chapter_id=chapter.id,
        title="Les accords",
        position=1,
        source_text="Le verbe s'accorde avec son sujet.",
        status="approved",
        validated_by=other_adult.id,
        validator_type="adult",
        validated_at=datetime.now(UTC),
    )
    db_session.add(subsection)
    db_session.flush()

    add_version(
        db_session,
        subsection,
        other_adult,
        1,
        subsection.source_text,
    )

    with pytest.raises(ValueError, match="not found"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id],
        )


def test_get_validated_sources_rejects_unvalidated_latest_version(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]

    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        "Ancienne version validée.",
    )

    latest_version = SubsectionVersion(
        subsection_id=subsection.id,
        version_number=2,
        source_text="Nouvelle version non validée.",
        content_hash=hashlib.sha256(
            "Nouvelle version non validée.".encode()
        ).hexdigest(),
    )
    db_session.add(latest_version)
    db_session.flush()

    with pytest.raises(ValueError, match="not validated"):
        get_validated_sources(
            db_session,
            source_child.id,
            [subsection.id],
        )



def test_get_validated_sources_accepts_published_subsection(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]
    subsection.status = "published"
    db_session.flush()

    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        subsection.source_text,
    )

    result = get_validated_sources(
        db_session,
        source_child.id,
        [subsection.id],
    )

    assert len(result) == 1
    assert result[0].subsection_id == subsection.id


def test_get_validated_sources_preserves_content_hash(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]
    version = add_version(
        db_session,
        subsection,
        source_adult,
        1,
        subsection.source_text,
    )

    result = get_validated_sources(
        db_session,
        source_child.id,
        [subsection.id],
    )

    assert result[0].subsection_version_id == version.id
    assert result[0].content_hash == version.content_hash


def test_get_generation_run_sources_uses_pinned_version(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]

    original_text = "Contenu validé au moment de la génération."
    original_version = add_version(
        db_session,
        subsection,
        source_adult,
        1,
        original_text,
    )

    sources = get_validated_sources(
        db_session,
        source_child.id,
        [subsection.id],
    )

    run = create_generation_run(
    db_session,
    sources=sources,
    operation_type="revision_sheet",
    request_payload={"scope": "subsections"},
    )

    newer_text = "Contenu modifié et validé ultérieurement."
    add_version(
        db_session,
        subsection,
        source_adult,
        2,
        newer_text,
    )

    result = get_generation_run_sources(db_session, run.id)

    assert len(result) == 1
    assert result[0].subsection_id == subsection.id
    assert result[0].subsection_version_id == original_version.id
    assert result[0].position == 1
    assert result[0].source_text == original_text
    assert result[0].content_hash == original_version.content_hash


def test_get_generation_run_context_returns_child_grade_and_subject(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    subsection = source_subsections[0]

    add_version(
        db_session,
        subsection,
        source_adult,
        1,
        subsection.source_text,
    )

    sources = get_validated_sources(
        db_session,
        source_child.id,
        [subsection.id],
    )

    run = create_generation_run(
        db_session,
        sources=sources,
        operation_type="revision_sheet",
        request_payload={"scope": "subsections"},
    )

    context = get_generation_run_context(db_session, run.id)

    assert context.grade_level == "6e"
    assert context.subject == "Mathématiques"


def test_get_generation_run_context_rejects_multiple_subjects(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    first_subsection = source_subsections[0]

    add_version(
        db_session,
        first_subsection,
        source_adult,
        1,
        first_subsection.source_text,
    )

    # Create a second subject for the same child.
    subject = Subject(
        child_id=source_child.id,
        name="Français",
        position=2,
    )
    db_session.add(subject)
    db_session.flush()

    chapter = Chapter(
        subject_id=subject.id,
        title="La grammaire",
        position=1,
    )
    db_session.add(chapter)
    db_session.flush()

    second_subsection = Subsection(
        chapter_id=chapter.id,
        title="Le sujet et le verbe",
        position=1,
        source_text="Le verbe s'accorde avec son sujet.",
        status="approved",
        validated_by=source_adult.id,
        validator_type="adult",
        validated_at=datetime.now(UTC),
    )
    db_session.add(second_subsection)
    db_session.flush()

    add_version(
        db_session,
        second_subsection,
        source_adult,
        1,
        second_subsection.source_text,
    )

    sources = get_validated_sources(
        db_session,
        source_child.id,
        [first_subsection.id, second_subsection.id],
    )

    run = create_generation_run(
        db_session,
        sources=sources,
        operation_type="revision_sheet",
        request_payload={"scope": "subsections"},
    )

    with pytest.raises(
        ValueError,
        match="single subject",
    ):
        get_generation_run_context(db_session, run.id)


def test_get_generation_run_context_rejects_multiple_children(
    db_session: Session,
    source_child: Child,
    source_adult: AdultUser,
    source_subsections: list[Subsection],
) -> None:
    first_subsection = source_subsections[0]

    add_version(
        db_session,
        first_subsection,
        source_adult,
        1,
        first_subsection.source_text,
    )

    # Create a second child.
    second_child = Child(
        adult_user_id=source_adult.id,
        first_name="SecondGenerationSourcesChild",
        password_hash=hash_password("SecondChildPassword123"),
        grade_level="CM2",
        is_active=True,
    )
    db_session.add(second_child)
    db_session.flush()

    # Create the same subject for the second child.
    second_subject = Subject(
        child_id=second_child.id,
        name="Mathématiques",
        position=1,
    )
    db_session.add(second_subject)
    db_session.flush()

    second_chapter = Chapter(
        subject_id=second_subject.id,
        title="Les opérations",
        position=1,
    )
    db_session.add(second_chapter)
    db_session.flush()

    second_subsection = Subsection(
        chapter_id=second_chapter.id,
        title="La multiplication",
        position=1,
        source_text="La multiplication est une addition répétée.",
        status="approved",
        validated_by=source_adult.id,
        validator_type="adult",
        validated_at=datetime.now(UTC),
    )
    db_session.add(second_subsection)
    db_session.flush()

    add_version(
        db_session,
        second_subsection,
        source_adult,
        1,
        second_subsection.source_text,
    )

    # Build the generation sources.
    first_sources = get_validated_sources(
        db_session,
        source_child.id,
        [first_subsection.id],
    )

    second_sources = get_validated_sources(
        db_session,
        second_child.id,
        [second_subsection.id],
    )

    sources = [
        first_sources[0],
        second_sources[0],
    ]

    sources[1] = GenerationSource(
        subsection_id=sources[1].subsection_id,
        subsection_version_id=sources[1].subsection_version_id,
        position=2,
        title=sources[1].title,
        source_text=sources[1].source_text,
        content_hash=sources[1].content_hash,
    )

    # The generation run must reject sources from multiple children.
    with pytest.raises(
        ValueError,
        match="same child",
    ):
        create_generation_run(
            db_session,
            sources=sources,
            operation_type="revision_sheet",
            request_payload={"scope": "subsections"},
        )