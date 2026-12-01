

import pytest
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from api.models import (
    Chapter,
    Child,
    ExerciseAttempt,
    ExerciseSession,
    RevisionSheet,
    Subject,
    Subsection,
)
from api.models.accounts import AdultUser
from api.models.resources import Exercise, ExerciseSet


def _create_test_child(
    db_session: Session,
    first_name: str,
) -> Child:
    adult = AdultUser(
        username="integration_test_parent",
        password_hash="test-only-hash",
        is_active=True,
    )
    db_session.add(adult)
    db_session.flush()

    child = Child(
        adult_user_id=adult.id,
        first_name=first_name,
        password_hash="test-only-hash",
        grade_level="6e",
    )
    db_session.add(child)
    db_session.flush()

    return child


def test_curriculum_hierarchy_persists_in_postgres(db_session: Session) -> None:

    child = _create_test_child(db_session, "Test RéviPote")
    subject = Subject(name="Mathématiques", position=1)
    chapter = Chapter(title="Les fractions", position=1)
    subsection = Subsection(
        title="Comparer des fractions",
        position=1,
        source_text="Deux fractions peuvent être comparées.",
    )

    subject.chapters.append(chapter)
    chapter.subsections.append(subsection)
    subject.child_id = child.id
    db_session.add(subject)
    db_session.commit()

    child_id = child.id
    subsection_id = subsection.id

    # Expire les objets pour forcer une nouvelle lecture depuis PostgreSQL.
    db_session.expire_all()

    persisted_child = db_session.get(Child, child_id)
    persisted_subsection = db_session.get(Subsection, subsection_id)

    assert persisted_child is not None
    assert persisted_child.first_name == "Test RéviPote"

    assert persisted_subsection is not None
    assert persisted_subsection.title == "Comparer des fractions"
    assert persisted_subsection.chapter.title == "Les fractions"
    assert persisted_subsection.chapter.subject.name == "Mathématiques"
    assert persisted_subsection.chapter.subject.child_id == child_id

def test_subject_position_must_be_positive(db_session: Session) -> None:
    child = _create_test_child(db_session, "Test Contrainte")
    invalid_subject = Subject(
        child_id=child.id,
        name="Mathématiques",
        position=0,
    )
    db_session.add(invalid_subject)

    with pytest.raises(IntegrityError):
        db_session.flush()

    db_session.rollback()

def test_subject_name_must_be_unique_per_child(
    db_session: Session,
) -> None:
    child = _create_test_child(db_session, "Test Unicité")
    first_subject = Subject(
        child_id=child.id,
        name="Mathématiques",
        position=1,
    )
    db_session.add(first_subject)
    db_session.flush()

    duplicate_subject = Subject(
        child_id=child.id,
        name="Mathématiques",
        position=2,
    )
    db_session.add(duplicate_subject)

    with pytest.raises(IntegrityError):
        db_session.flush()



def test_revision_sheet_persists_with_polymorphic_type(
    db_session: Session,
) -> None:
    child = _create_test_child(db_session, "Test Fiche")
    subject = Subject(name="Français", position=1)
    chapter = Chapter(title="Le sujet et le verbe", position=1)
    subsection = Subsection(
        title="Identifier le sujet",
        position=1,
        source_text="Le sujet indique qui fait l'action.",
    )
    subject.chapters.append(chapter)
    chapter.subsections.append(subsection)
    subject.child_id = child.id
    db_session.add(subject)
    db_session.flush()
    sheet = RevisionSheet(
        scope="subsections",
        status="draft",
        title="Reconnaître le sujet",
        content="Le sujet commande généralement l'accord du verbe.",
        subsections=[subsection],
    )
    db_session.add(sheet)
    db_session.flush()

    sheet_id = sheet.id
    db_session.expire_all()

    persisted_sheet = db_session.get(RevisionSheet, sheet_id)

    assert persisted_sheet is not None
    assert persisted_sheet.resource_type == "revision_sheet"
    assert persisted_sheet.title == "Reconnaître le sujet"
    assert persisted_sheet.content == (
        "Le sujet commande généralement l'accord du verbe."
    )
    assert persisted_sheet.status == "draft"
    assert len(persisted_sheet.subsections) == 1
    assert persisted_sheet.subsections[0].title == "Identifier le sujet"


def test_exercise_set_persists_with_exercises(
    db_session: Session,
) -> None:
    child = _create_test_child(db_session, "Test Exercices")
    subject = Subject(name="Mathématiques", position=1)
    chapter = Chapter(title="Les fractions", position=1)
    subsection = Subsection(
        title="Comparer des fractions",
        position=1,
        source_text="Comparer deux fractions.",
    )

    subject.chapters.append(chapter)
    chapter.subsections.append(subsection)
    subject.child_id = child.id
    db_session.add(subject)
    db_session.flush()

    exercise_set = ExerciseSet(
        scope="subsections",
        status="draft",
        title="Réviser les fractions",
        instructions="Réponds à chaque question.",
        subsections=[subsection],
        exercises=[
            Exercise(
                position=1,
                exercise_type="short_answer",
                statement="Quelle fraction est la plus grande : 1/2 ou 1/4 ?",
                expected_answer="1/2",
                accepted_answers=["1/2"],
                correction="1/2 est plus grand que 1/4.",
                explanation="Une moitié est plus grande qu'un quart.",
                reasoning_type="application",
                source_evidence=[
                    {
                        "subsection_position": 1,
                        "evidence": "Comparer deux fractions.",
                    }
                ],
                points=1,
            )
        ],
    )

    db_session.add(exercise_set)
    db_session.flush()

    exercise_set_id = exercise_set.id
    db_session.expire_all()

    persisted_set = db_session.get(ExerciseSet, exercise_set_id)

    assert persisted_set is not None
    assert persisted_set.resource_type == "exercise_set"
    assert persisted_set.title == "Réviser les fractions"
    assert persisted_set.instructions == "Réponds à chaque question."
    assert len(persisted_set.exercises) == 1

    exercise = persisted_set.exercises[0]
    assert exercise.position == 1
    assert exercise.expected_answer == "1/2"
    assert exercise.accepted_answers == ["1/2"]
    assert exercise.correction == "1/2 est plus grand que 1/4."
    assert exercise.explanation == "Une moitié est plus grande qu'un quart."
    assert exercise.exercise_set_id == exercise_set_id


def test_exercise_session_and_attempt_persist_in_postgres(
    db_session: Session,
) -> None:
    child = _create_test_child(db_session, "Test Session")

    exercise_set = ExerciseSet(
        scope="subsections",
        status="draft",
        title="Calcul mental",
        instructions="Réponds à la question.",
        exercises=[
            Exercise(
                position=1,
                exercise_type="short_answer",
                statement="Combien font 6 × 7 ?",
                expected_answer="42",
                accepted_answers=["42"],
                correction="6 × 7 = 42.",
                explanation="Six groupes de sept font quarante-deux.",
                reasoning_type="application",
                source_evidence=[
                    {
                        "subsection_position": 1,
                        "evidence": "Calculer un produit.",
                    }
                ],
                points=2,
            )
        ],
    )
    db_session.add(exercise_set)
    db_session.flush()

    exercise = exercise_set.exercises[0]

    session = ExerciseSession(
        child_id=child.id,
        exercise_set_id=exercise_set.id,
        status="in_progress",
        score=2,
        max_score=2,
        attempts=[
            ExerciseAttempt(
                exercise_id=exercise.id,
                attempt_number=1,
                answer="42",
                is_correct=True,
                points_awarded=2,
            )
        ],
    )
    db_session.add(session)
    db_session.flush()

    session_id = session.id
    db_session.expire_all()

    persisted_session = db_session.get(ExerciseSession, session_id)

    assert persisted_session is not None
    assert persisted_session.status == "in_progress"
    assert persisted_session.score == 2
    assert persisted_session.max_score == 2
    assert len(persisted_session.attempts) == 1

    attempt = persisted_session.attempts[0]
    assert attempt.answer == "42"
    assert attempt.is_correct is True
    assert attempt.points_awarded == 2
    assert attempt.attempt_number == 1


def test_attempt_number_must_be_positive(db_session: Session) -> None:
    child = _create_test_child(db_session, "Test Tentative Invalide")
    exercise_set = ExerciseSet(
        scope="subsections",
        status="draft",
        title="Test contrainte",
        instructions="Réponds.",
        exercises=[
            Exercise(
                position=1,
                exercise_type="short_answer",
                statement="Combien font 2 + 2 ?",
                expected_answer="4",
                correction="2 + 2 = 4.",
                explanation="Deux et deux font quatre.",
                reasoning_type="application",
                source_evidence=[
                    {
                        "subsection_position": 1,
                        "evidence": "Additionner deux nombres.",
                    }
                ],
                points=1,
            )
        ],
    )

    db_session.add_all([child, exercise_set])
    db_session.flush()

    exercise = exercise_set.exercises[0]
    session = ExerciseSession(
        child_id=child.id,
        exercise_set_id=exercise_set.id,
    )
    
    invalid_attempt = ExerciseAttempt(
        session_id=session.id,
        exercise_id=exercise.id,
        attempt_number=0,
        answer="4",
    )
    db_session.add(invalid_attempt)

    with pytest.raises(IntegrityError):
        db_session.flush()


def test_attempt_points_awarded_must_be_nonnegative(
    db_session: Session,
) -> None:
    child = _create_test_child(db_session, "Test Points Invalides")
    exercise_set = ExerciseSet(
        scope="subsections",
        status="draft",
        title="Test points",
        instructions="Réponds.",
        exercises=[
            Exercise(
                position=1,
                exercise_type="short_answer",
                statement="Combien font 3 + 3 ?",
                expected_answer="6",
                correction="3 + 3 = 6.",
                explanation="Trois et trois font six.",
                reasoning_type="application",
                source_evidence=[
                    {
                        "subsection_position": 1,
                        "evidence": "Additionner deux nombres.",
                    }
                ],
                points=1,
            )
        ],
    )

    db_session.add_all([child, exercise_set])
    db_session.flush()

    exercise = exercise_set.exercises[0]
    session = ExerciseSession(
        child_id=child.id,
        exercise_set_id=exercise_set.id,
    )
    db_session.add(session)
    db_session.flush()

    invalid_attempt = ExerciseAttempt(
        session_id=session.id,
        exercise_id=exercise.id,
        attempt_number=1,
        answer="6",
        points_awarded=-1,
    )
    db_session.add(invalid_attempt)

    with pytest.raises(IntegrityError):
        db_session.flush()
