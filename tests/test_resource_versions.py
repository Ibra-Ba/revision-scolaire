import hashlib
from datetime import UTC, datetime

from sqlalchemy.orm import Session

from api.models.accounts import AdultUser, Child
from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from api.models.resources import (
    Exercise,
    ExerciseSet,
    ExerciseSetVersion,
    ResourceVersion,
    RevisionSheet,
    RevisionSheetVersion,
)
from api.schemas.generation import ExerciseSetContent, RevisionSheetContent
from api.services.generation.sources import GenerationSource
from api.services.resources.versions import (
    create_initial_resource,
    create_next_version,
)
from core.security import hash_password


def create_validated_source(
    db_session: Session,
) -> tuple[Child, Chapter, GenerationSource]:
    adult = AdultUser(
        username="resource_versions_parent",
        password_hash=hash_password("AdultPassword123"),
        is_active=True,
    )
    db_session.add(adult)
    db_session.flush()

    child = Child(
        adult_user_id=adult.id,
        first_name="ResourceVersionsChild",
        password_hash=hash_password("ChildPassword123"),
        grade_level="6e",
        is_active=True,
    )
    db_session.add(child)
    db_session.flush()

    subject = Subject(
        child_id=child.id,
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

    source_text = "Une moitié est supérieure à un quart."

    subsection = Subsection(
        chapter_id=chapter.id,
        title="Comparer des fractions",
        position=1,
        source_text=source_text,
        status="approved",
    )
    db_session.add(subsection)
    db_session.flush()

    subsection_version = SubsectionVersion(
        subsection_id=subsection.id,
        version_number=1,
        source_text=source_text,
        content_hash=hashlib.sha256(
            source_text.encode("utf-8")
        ).hexdigest(),
        validated_by=adult.id,
        validator_type="adult",
        validated_at=datetime.now(UTC),
    )
    db_session.add(subsection_version)
    db_session.flush()

    source = GenerationSource(
        subsection_id=subsection.id,
        subsection_version_id=subsection_version.id,
        position=1,
        title=subsection.title,
        source_text=source_text,
        content_hash=subsection_version.content_hash,
    )

    return child, chapter, source


def test_create_initial_revision_sheet(
    db_session: Session,
) -> None:
    _, chapter, source = create_validated_source(db_session)

    content = RevisionSheetContent(
        schema_version="1.0",
        title="Réviser les fractions",
        grade_level="6e",
        subject="Mathématiques",
        sections=[
            {
                "title": "Comparer les fractions",
                "content": "Une moitié est supérieure à un quart.",
                "key_points": ["1/2 est supérieur à 1/4."],
            }
        ],
    )

    resource = create_initial_resource(
        db_session,
        content=content,
        sources=[source],
        scope="chapter",
        chapter_id=chapter.id,
        created_by_type="ai",
    )

    assert isinstance(resource, RevisionSheet)
    assert resource.resource_type == "revision_sheet"
    assert resource.scope == "chapter"
    assert resource.chapter_id == chapter.id
    assert resource.status == "draft"
    assert resource.current_version_id is None

    assert len(resource.versions) == 1

    version = resource.versions[0]
    assert isinstance(version, ResourceVersion)
    assert version.version_number == 1
    assert version.status == "draft"

    sheet_version = db_session.get(
        RevisionSheetVersion,
        version.id,
    )
    assert sheet_version is not None
    assert sheet_version.title == content.title
    assert sheet_version.content == content.model_dump(mode="json")
    assert sheet_version.schema_version == "1.0"

    assert len(version.subsection_versions) == 1
    assert version.subsection_versions[0].id == source.subsection_version_id

    # Les anciens champs restent des miroirs de compatibilité.
    assert resource.title == content.title
    assert resource.content



def test_create_initial_exercise_set(
    db_session: Session,
) -> None:
    _, chapter, source = create_validated_source(db_session)

    content = ExerciseSetContent(
        schema_version="1.0",
        title="S'entraîner sur les fractions",
        grade_level="6e",
        subject="Mathématiques",
        instructions="Réponds aux dix questions.",
        exercises=[
            {
                "position": position,
                "exercise_type": "short_answer",
                "statement": f"Question numéro {position} : combien font 1 + 1 ?",
                "points": 1,
                "expected_answer": "2",
                "accepted_answers": ["2"],
                "correction": "1 + 1 = 2.",
                "explanation": "On additionne les deux unités.",
                "reasoning_type": "memorization",
                "source_evidence": [
                    {
                        "subsection_position": 1,
                        "evidence": "Une moitié est supérieure à un quart.",
                    }
                ],
            }
            for position in range(1, 11)
        ],
    )

    resource = create_initial_resource(
        db_session,
        content=content,
        sources=[source],
        scope="chapter",
        chapter_id=chapter.id,
        created_by_type="ai",
    )

    assert isinstance(resource, ExerciseSet)
    assert resource.resource_type == "exercise_set"
    assert resource.status == "draft"
    assert resource.current_version_id is None

    assert resource.title == content.title
    assert resource.instructions == content.instructions

    assert len(resource.versions) == 1
    version = resource.versions[0]

    assert version.version_number == 1
    assert version.status == "draft"

    exercise_set_version = db_session.get(
        ExerciseSetVersion,
        version.id,
    )

    assert exercise_set_version is not None
    assert exercise_set_version.title == content.title
    assert exercise_set_version.instructions == content.instructions
    assert exercise_set_version.schema_version == "1.0"

    exercises = list(
        db_session.query(Exercise)
        .filter_by(exercise_set_version_id=version.id)
        .order_by(Exercise.position)
        .all()
    )

    assert len(exercises) == 10
    assert [exercise.position for exercise in exercises] == list(range(1, 11))
    assert all(exercise.exercise_set_id == resource.id for exercise in exercises)
    assert all(exercise.points == 1 for exercise in exercises)



def test_create_next_revision_sheet_version(
    db_session: Session,
) -> None:
    _, chapter, source = create_validated_source(db_session)

    first_content = RevisionSheetContent(
        schema_version="1.0",
        title="Réviser les fractions",
        grade_level="6e",
        subject="Mathématiques",
        sections=[
            {
                "title": "Comparer les fractions",
                "content": "Une moitié est supérieure à un quart.",
                "key_points": ["1/2 est supérieur à 1/4."],
            }
        ],
    )

    resource = create_initial_resource(
        db_session,
        content=first_content,
        sources=[source],
        scope="chapter",
        chapter_id=chapter.id,
        created_by_type="ai",
    )

    first_version = resource.versions[0]
    first_version_id = first_version.id

    # Simulation de la publication de la première version.
    first_version.status = "published"
    resource.current_version_id = first_version.id
    resource.status = "published"
    db_session.flush()

    second_content = RevisionSheetContent(
        schema_version="1.0",
        title="Réviser les fractions - approfondissement",
        grade_level="6e",
        subject="Mathématiques",
        sections=[
            {
                "title": "Comparer et ordonner les fractions",
                "content": "Pour comparer deux fractions, on peut les ramener au même dénominateur.",
                "key_points": ["Utiliser un dénominateur commun."],
            }
        ],
    )

    second_version = create_next_version(
        db_session,
        resource_id=resource.id,
        content=second_content,
        sources=[source],
        created_by_type="ai",
    )

    db_session.refresh(resource)

    assert second_version.id != first_version_id
    assert second_version.version_number == 2
    assert second_version.status == "draft"

    # La version publiée reste inchangée.
    assert first_version.status == "published"

    first_sheet_version = db_session.get(
        RevisionSheetVersion,
        first_version_id,
    )
    assert first_sheet_version is not None
    assert first_sheet_version.title == first_content.title
    assert first_sheet_version.content == first_content.model_dump(mode="json")

    # Le pointeur courant reste sur la version publiée.
    assert resource.current_version_id == first_version_id

    # Les deux versions coexistent sous la même ressource.
    assert len(resource.versions) == 2
    assert {version.version_number for version in resource.versions} == {1, 2}


def test_create_next_revision_sheet_version_after_rejection(db_session: Session) -> None:
    _, chapter, source = create_validated_source(db_session)

    first_content = RevisionSheetContent.model_validate(
        {
            "schema_version": "1.0",
            "title": "Première fiche",
            "grade_level": "CM2",
            "subject": "Mathématiques",
            "sections": [
                {
                    "title": "Les nombres",
                    "content": "Comprendre les nombres entiers.",
                    "key_points": ["Un nombre entier ne comporte pas de partie décimale."],
                }
            ],
            "vocabulary": [],
            "examples": [],
            "important_to_remember": [],
        }
    )

    resource = create_initial_resource(
        db_session,
        content=first_content,
        sources=[source],
        scope="chapter",
        chapter_id=chapter.id,
    )

    first_version = resource.versions[0]
    first_version.status = "rejected"
    db_session.flush()

    original_version_id = first_version.id
    original_version_number = first_version.version_number
    original_content = dict(first_version.revision_sheet_version.content)
    original_title = first_version.revision_sheet_version.title

    second_content = RevisionSheetContent.model_validate(
        {
            "schema_version": "1.0",
            "title": "Deuxième fiche",
            "grade_level": "CM2",
            "subject": "Mathématiques",
            "sections": [
                {
                    "title": "Les nombres",
                    "content": "Comprendre les nombres entiers.",
                    "key_points": ["Un nombre entier ne comporte pas de partie décimale."],
                }
            ],
            "vocabulary": [],
            "examples": [],
            "important_to_remember": [],
        }
    )

    new_version = create_next_version(
        db_session,
        resource_id=resource.id,
        content=second_content,
        sources=[source],
    )

    db_session.refresh(resource)
    db_session.refresh(first_version)

    assert first_version.id == original_version_id
    assert first_version.version_number == original_version_number
    assert first_version.status == "rejected"

    assert first_version.revision_sheet_version.title == original_title
    assert first_version.revision_sheet_version.content == original_content

    assert new_version.version_number == original_version_number + 1
    assert new_version.status == "draft"
    assert new_version.id != first_version.id

    assert resource.current_version_id is None
    assert resource.version == original_version_number + 1
    assert resource.status == "draft"


def test_create_next_revision_sheet_version_preserves_source_associations(
    db_session: Session,
) -> None:
    _, _, source = create_validated_source(db_session)

    first_content = RevisionSheetContent.model_validate(
        {
            "schema_version": "1.0",
            "title": "Première fiche",
            "grade_level": "CM2",
            "subject": "Mathématiques",
            "sections": [
                {
                    "title": "Les nombres",
                    "content": "Comprendre les nombres entiers.",
                    "key_points": ["Un nombre entier ne comporte pas de partie décimale."],
                }
            ],
            "vocabulary": [],
            "examples": [],
            "important_to_remember": [],
        }
    )

    resource = create_initial_resource(
        db_session,
        content=first_content,
        sources=[source],
        scope="subsections",
    )

    first_version = resource.versions[0]
    original_source_ids = [
        subsection_version.id
        for subsection_version in first_version.subsection_versions
    ]

    assert original_source_ids == [source.subsection_version_id]

    original_source = db_session.get(
        SubsectionVersion,
        source.subsection_version_id,
    )
    assert original_source is not None

    new_source_text = (
        "Les nombres entiers sont des nombres sans partie décimale. "
        "Ils peuvent être positifs, négatifs ou nuls."
    )
    new_source_hash = hashlib.sha256(
        new_source_text.encode("utf-8")
    ).hexdigest()

    new_source_version = SubsectionVersion(
        subsection_id=source.subsection_id,
        version_number=original_source.version_number + 1,
        source_text=new_source_text,
        content_hash=new_source_hash,
        validated_by=original_source.validated_by,
        validator_type=original_source.validator_type,
        validated_at=datetime.now(UTC),
    )
    db_session.add(new_source_version)
    db_session.flush()

    new_source = GenerationSource(
        subsection_id=source.subsection_id,
        subsection_version_id=new_source_version.id,
        position=1,
        title=source.title,
        source_text=new_source_text,
        content_hash=new_source_hash,
    )

    second_content = RevisionSheetContent.model_validate(
        {
            "schema_version": "1.0",
            "title": "Deuxième fiche",
            "grade_level": "CM2",
            "subject": "Mathématiques",
            "sections": [
                {
                    "title": "Les nombres entiers",
                    "content": "Approfondir les nombres entiers.",
                    "key_points": ["Les nombres entiers peuvent être positifs, négatifs ou nuls."],
                }
            ],
            "vocabulary": [],
            "examples": [],
            "important_to_remember": [],
        }
    )

    second_version = create_next_version(
        db_session,
        resource_id=resource.id,
        content=second_content,
        sources=[new_source],
    )

    db_session.refresh(first_version)
    db_session.refresh(second_version)

    first_source_ids_after = [
        subsection_version.id
        for subsection_version in first_version.subsection_versions
    ]
    second_source_ids = [
        subsection_version.id
        for subsection_version in second_version.subsection_versions
    ]

    assert first_source_ids_after == original_source_ids
    assert second_source_ids == [new_source_version.id]
    assert second_source_ids != first_source_ids_after


def test_create_next_exercise_set_version_preserves_exercises(
    db_session: Session,
) -> None:
    _, chapter, source = create_validated_source(db_session)

    first_content = ExerciseSetContent(
        schema_version="1.0",
        title="Première série sur les fractions",
        grade_level="6e",
        subject="Mathématiques",
        instructions="Réponds aux dix questions.",
        exercises=[
            {
                "position": position,
                "exercise_type": "short_answer",
                "statement": f"Première série - question {position} : combien font 1 + 1 ?",
                "points": 1,
                "expected_answer": "2",
                "accepted_answers": ["2"],
                "correction": "1 + 1 = 2.",
                "explanation": "On additionne les deux unités.",
                "reasoning_type": "memorization",
                "source_evidence": [
                    {
                        "subsection_position": 1,
                        "evidence": "Une moitié est supérieure à un quart.",
                    }
                ],
            }
            for position in range(1, 11)
        ],
    )

    resource = create_initial_resource(
        db_session,
        content=first_content,
        sources=[source],
        scope="chapter",
        chapter_id=chapter.id,
        created_by_type="ai",
    )

    first_version = resource.versions[0]

    first_exercises = (
        db_session.query(Exercise)
        .filter_by(exercise_set_version_id=first_version.id)
        .order_by(Exercise.position)
        .all()
    )

    assert len(first_exercises) == 10

    first_exercise_ids = {exercise.id for exercise in first_exercises}
    first_exercise_snapshot = [
        (
            exercise.position,
            exercise.statement,
            exercise.expected_answer,
            exercise.correction,
        )
        for exercise in first_exercises
    ]

    second_content = ExerciseSetContent(
        schema_version="1.0",
        title="Deuxième série sur les fractions",
        grade_level="6e",
        subject="Mathématiques",
        instructions="Réponds aux dix nouvelles questions.",
        exercises=[
            {
                "position": position,
                "exercise_type": "short_answer",
                "statement": f"Deuxième série - question {position} : combien font 1 + 2 ?",
                "points": 1,
                "expected_answer": "3",
                "accepted_answers": ["3"],
                "correction": "1 + 2 = 3.",
                "explanation": "On additionne une unité et deux unités.",
                "reasoning_type": "memorization",
                "source_evidence": [
                    {
                        "subsection_position": 1,
                        "evidence": "Une moitié est supérieure à un quart.",
                    }
                ],
            }
            for position in range(1, 11)
        ],
    )

    second_version = create_next_version(
        db_session,
        resource_id=resource.id,
        content=second_content,
        sources=[source],
        created_by_type="ai",
    )

    second_exercises = (
        db_session.query(Exercise)
        .filter_by(exercise_set_version_id=second_version.id)
        .order_by(Exercise.position)
        .all()
    )

    db_session.refresh(first_version)

    # Chaque version possède exactement dix exercices.
    assert len(first_exercises) == 10
    assert len(second_exercises) == 10

    # Les positions sont indépendantes et consécutives.
    expected_positions = list(range(1, 11))
    assert [exercise.position for exercise in first_exercises] == expected_positions
    assert [exercise.position for exercise in second_exercises] == expected_positions

    # Les deux versions possèdent des exercices distincts.
    second_exercise_ids = {exercise.id for exercise in second_exercises}
    assert first_exercise_ids.isdisjoint(second_exercise_ids)

    # Les exercices de la première version n'ont pas été modifiés.
    assert first_exercise_snapshot == [
        (
            exercise.position,
            exercise.statement,
            exercise.expected_answer,
            exercise.correction,
        )
        for exercise in first_exercises
    ]

    # La nouvelle version possède bien ses propres contenus.
    assert all(
        exercise.statement.startswith("Deuxième série")
        for exercise in second_exercises
    )
    assert all(exercise.expected_answer == "3" for exercise in second_exercises)

    # Les deux séries restent rattachées à la même ressource stable.
    assert all(exercise.exercise_set_id == resource.id for exercise in first_exercises)
    assert all(exercise.exercise_set_id == resource.id for exercise in second_exercises)

    # Vérification du versionnement.
    assert first_version.version_number == 1
    assert second_version.version_number == 2
    assert second_version.status == "draft"
    assert first_version.id != second_version.id