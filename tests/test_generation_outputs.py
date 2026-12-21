
import hashlib
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import (
    AdultUser,
    Child,
    GenerationRun,
    GenerationRunOutput,
)
from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from api.models.resources import (
    Resource,
    ResourceVersion,
    RevisionSheet,
)
from api.schemas.generation import RevisionSheetContent
from api.services.generation.runs import create_generation_run
from api.services.generation.sources import get_validated_sources
from core.security import hash_password


def test_persist_initial_revision_sheet_output(
    db_session: Session,
) -> None:
    from api.services.generation.outputs import persist_generation_output

    # 1. Préparation du contexte pédagogique.
    adult = AdultUser(
        username="generation_outputs_adult",
        password_hash=hash_password("AdultPassword123"),
        is_active=True,
    )
    db_session.add(adult)
    db_session.flush()

    child = Child(
        adult_user_id=adult.id,
        first_name="GenerationOutputsChild",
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

    # 2. Récupération des sources validées.
    sources = get_validated_sources(
        db_session,
        child.id,
        [subsection.id],
    )

    # 3. Création du GenerationRun.
    run = create_generation_run(
        db_session,
        sources,
        operation_type="revision_sheet",
        request_payload={
            "scope": "chapter",
            "chapter_id": str(chapter.id),
        },
    )

    # 4. Attribution du run à un worker.

    now = datetime.now(UTC)

    run.status = "running"
    run.attempt_count = 1
    run.worker_id = "worker-current"
    run.started_at = now
    run.heartbeat_at = now
    run.lease_expires_at = now + timedelta(minutes=5)

    db_session.flush()

    # 5. Contenu généré et validé par Pydantic.
    content = RevisionSheetContent(
        schema_version="1.0",
        title="Réviser les fractions",
        grade_level="6e",
        subject="Mathématiques",
        sections=[
            {
                "title": "Comparer les fractions",
                "content": source_text,
                "key_points": ["1/2 est supérieur à 1/4."],
            }
        ],
    )

    # 6. Persistance de la ressource et de sa sortie.
    output = persist_generation_output(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=1,
        content=content,
        sources=sources,
        input_tokens=100,
        output_tokens=200,
        estimated_cost_eur=None,
    )

    from api.services.generation.outputs import (
        get_existing_generation_output,
    )

    # Une sortie déjà persistée doit être retrouvée directement.
    existing_output = get_existing_generation_output(
        db_session,
        run_id=run.id,
    )

    assert existing_output is not None
    assert existing_output.generation_run_id == output.generation_run_id
    assert existing_output.resource_id == output.resource_id
    assert existing_output.resource_version_id == output.resource_version_id
    assert existing_output.input_tokens == output.input_tokens
    assert existing_output.output_tokens == output.output_tokens

        # 7. Un second appel doit réutiliser la sortie existante.
    repeated_output = persist_generation_output(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=1,
        content=content,
        sources=sources,
        input_tokens=100,
        output_tokens=200,
        estimated_cost_eur=None,
    )
    assert repeated_output.generation_run_id == output.generation_run_id
    assert repeated_output.resource_id == output.resource_id
    assert repeated_output.resource_version_id == output.resource_version_id
    
    # 7. Vérification de la sortie.
    assert isinstance(output, GenerationRunOutput)
    assert output.generation_run_id == run.id
    assert output.resource_id is not None
    assert output.resource_version_id is not None
    assert output.input_tokens == 100
    assert output.output_tokens == 200
    assert output.estimated_cost_eur is None

    # 8. Vérification de la ressource.
    resource = db_session.get(Resource, output.resource_id)

    assert isinstance(resource, RevisionSheet)
    assert resource.resource_type == "revision_sheet"
    assert resource.status == "draft"
    assert resource.current_version_id is None

    version = db_session.get(ResourceVersion, output.resource_version_id)

    assert version is not None
    assert version.version_number == 1
    assert version.status == "draft"

    # Une seule sortie doit être associée au run.
    outputs = db_session.scalars(
        select(GenerationRunOutput).where(
            GenerationRunOutput.generation_run_id == run.id
        )
    ).all()

    assert len(outputs) == 1

    # Le service ne doit pas finaliser lui-même le GenerationRun.
    persisted_run = db_session.get(GenerationRun, run.id)
    assert persisted_run is not None
    assert persisted_run.status == "running"

    # 9. Création d'un second run pour régénérer la même ressource.
    regeneration_run = create_generation_run(
        db_session,
        sources,
        operation_type="revision_sheet",
        request_payload={
            "resource_id": str(resource.id),
        },
    )

    # Attribution au worker.
    now = datetime.now(UTC)
    regeneration_run.status = "running"
    regeneration_run.attempt_count = 1
    regeneration_run.worker_id = "worker-current"
    regeneration_run.started_at = now
    regeneration_run.heartbeat_at = now
    regeneration_run.lease_expires_at = now + timedelta(minutes=5)

    db_session.flush()

    # Nouveau contenu pour la deuxième version.
    regenerated_content = RevisionSheetContent(
        schema_version="1.0",
        title="Réviser les fractions - version 2",
        grade_level="6e",
        subject="Mathématiques",
        sections=[
            {
                "title": "Comparer les fractions",
                "content": source_text,
                "key_points": [
                    "1/2 est supérieur à 1/4.",
                    "Une fraction peut être comparée à une autre."
                ],
            }
        ],
    )

    regenerated_output = persist_generation_output(
        db_session,
        run_id=regeneration_run.id,
        worker_id="worker-current",
        attempt_count=1,
        content=regenerated_content,
        sources=sources,
        input_tokens=120,
        output_tokens=250,
        estimated_cost_eur=None,
    )

    # 10. Vérification de la régénération.
    assert regenerated_output.resource_id == resource.id
    assert regenerated_output.resource_version_id is not None
    assert regenerated_output.generation_run_id == regeneration_run.id

    regenerated_version = db_session.get(
        ResourceVersion,
        regenerated_output.resource_version_id,
    )

    assert regenerated_version is not None
    assert regenerated_version.version_number == 2
    assert regenerated_version.status == "draft"

    # La première version doit toujours exister et rester inchangée.
    first_version = db_session.get(ResourceVersion, output.resource_version_id)

    assert first_version is not None
    assert first_version.version_number == 1
    assert first_version.status == "draft"

    # Les deux sorties doivent pointer vers la même ressource,
    # mais vers deux versions différentes.
    assert regenerated_output.resource_version_id != output.resource_version_id

    versions = db_session.scalars(
        select(ResourceVersion)
        .where(ResourceVersion.resource_id == resource.id)
        .order_by(ResourceVersion.version_number)
    ).all()

    assert len(versions) == 2
    assert [version.version_number for version in versions] == [1, 2]

    # Deux runs distincts doivent avoir deux sorties distinctes.
    outputs = db_session.scalars(
        select(GenerationRunOutput).where(
            GenerationRunOutput.resource_id == resource.id
        )
    ).all()

    assert len(outputs) == 2
