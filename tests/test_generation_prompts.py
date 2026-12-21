from api.services.generation.prompts.exercise_set import (
    build_exercise_set_prompt,
)
from api.services.generation.prompts.revision_sheet import (
    build_revision_sheet_prompt,
)
from api.services.generation.sources import GenerationSource


def make_source(
    *,
    position: int,
    title: str,
    source_text: str,
) -> GenerationSource:
    return GenerationSource(
        subsection_id=None,
        subsection_version_id=None,
        position=position,
        title=title,
        source_text=source_text,
        content_hash="test-hash",
    )


def test_revision_sheet_prompt_rejects_empty_sources():
    try:
        build_revision_sheet_prompt(
            sources=[],
            grade_level="6e",
            subject="Histoire",
        )
    except ValueError as exc:
        assert "source" in str(exc).lower()
    else:
        raise AssertionError("Expected ValueError")


def test_revision_sheet_prompt_rejects_blank_grade_level():
    source = make_source(
        position=1,
        title="Première section",
        source_text="Contenu du cours.",
    )

    try:
        build_revision_sheet_prompt(
            sources=[source],
            grade_level=" ",
            subject="Histoire",
        )
    except ValueError as exc:
        assert "grade_level" in str(exc)
    else:
        raise AssertionError("Expected ValueError")


def test_revision_sheet_prompt_contains_metadata_and_source():
    source = make_source(
        position=1,
        title="Les premiers États",
        source_text="Les premières cités-États apparaissent.",
    )

    prompt = build_revision_sheet_prompt(
        sources=[source],
        grade_level="6e",
        subject="Histoire",
    )

    assert "NIVEAU SCOLAIRE : 6e" in prompt
    assert "MATIÈRE : Histoire" in prompt
    assert "Les premiers États" in prompt
    assert "Les premières cités-États apparaissent." in prompt


def test_revision_sheet_prompt_orders_sources_by_position():
    source_2 = make_source(
        position=2,
        title="Deuxième section",
        source_text="Contenu numéro deux.",
    )
    source_1 = make_source(
        position=1,
        title="Première section",
        source_text="Contenu numéro un.",
    )

    prompt = build_revision_sheet_prompt(
        sources=[source_2, source_1],
        grade_level="6e",
        subject="Histoire",
    )

    assert prompt.index("Contenu numéro un.") < prompt.index(
        "Contenu numéro deux."
    )


 
def test_exercise_set_prompt_rejects_empty_sources():
    try:
        build_exercise_set_prompt(
            sources=[],
            grade_level="6e",
            subject="Histoire",
        )
    except ValueError as exc:
        assert "source" in str(exc).lower()
    else:
        raise AssertionError("Expected ValueError")


def test_exercise_set_prompt_rejects_blank_grade_level():
    source = make_source(
        position=1,
        title="Première section",
        source_text="Contenu du cours.",
    )

    try:
        build_exercise_set_prompt(
            sources=[source],
            grade_level=" ",
            subject="Histoire",
        )
    except ValueError as exc:
        assert "grade_level" in str(exc)
    else:
        raise AssertionError("Expected ValueError")


def test_exercise_set_prompt_contains_generation_constraints():
    source = make_source(
        position=1,
        title="Les premiers États",
        source_text="Les premières cités-États apparaissent.",
    )

    prompt = build_exercise_set_prompt(
        sources=[source],
        grade_level="6e",
        subject="Histoire",
    )

    assert "exactement dix exercices" in prompt
    assert "source_evidence" in prompt
    assert "citation exacte et continue" in prompt
    assert "NIVEAU SCOLAIRE : 6e" in prompt
    assert "MATIÈRE : Histoire" in prompt


def test_exercise_set_prompt_orders_sources_by_position():
    source_2 = make_source(
        position=2,
        title="Deuxième section",
        source_text="Contenu numéro deux.",
    )
    source_1 = make_source(
        position=1,
        title="Première section",
        source_text="Contenu numéro un.",
    )

    prompt = build_exercise_set_prompt(
        sources=[source_2, source_1],
        grade_level="6e",
        subject="Histoire",
    )

    assert prompt.index("Contenu numéro un.") < prompt.index(
        "Contenu numéro deux."
    )
   