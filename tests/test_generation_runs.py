
import hashlib
from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import (
    AdultUser,
    Child,
    GenerationRun,
    GenerationRunSubsectionVersion,
)
from api.models.curriculum import (
    Chapter,
    Subject,
    Subsection,
    SubsectionVersion,
)
from core.security import hash_password


def create_version(
    db_session: Session,
    subsection: Subsection,
    adult: AdultUser,
) -> SubsectionVersion:
    source_text = subsection.source_text

    version = SubsectionVersion(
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
    db_session.add(version)
    db_session.flush()
    return version


def create_generation_context(
    db_session: Session,
) -> tuple[AdultUser, Child, list[Subsection]]:
    adult = AdultUser(
        username="generation_runs_adult",
        password_hash=hash_password("AdultPassword123"),
        is_active=True,
    )
    db_session.add(adult)
    db_session.flush()

    child = Child(
        adult_user_id=adult.id,
        first_name="GenerationRunsChild",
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

    subsections = [
        Subsection(
            chapter_id=chapter.id,
            title="Comparer des fractions",
            position=1,
            source_text="Une moitié est supérieure à un quart.",
            status="approved",
            validated_by=adult.id,
            validator_type="adult",
            validated_at=datetime.now(UTC),
        ),
        Subsection(
            chapter_id=chapter.id,
            title="Additionner des fractions",
            position=2,
            source_text="Pour additionner deux fractions, on utilise un dénominateur commun.",
            status="approved",
            validated_by=adult.id,
            validator_type="adult",
            validated_at=datetime.now(UTC),
        ),
    ]
    db_session.add_all(subsections)
    db_session.flush()

    for subsection in subsections:
        create_version(db_session, subsection, adult)

    return adult, child, subsections


def test_create_generation_run_with_one_source(
    db_session: Session,
) -> None:
    from api.services.generation.runs import create_generation_run
    from api.services.generation.sources import get_validated_sources

    _, child, subsections = create_generation_context(db_session)
    subsection = subsections[0]

    sources = get_validated_sources(
        db_session,
        child.id,
        [subsection.id],
    )

    run = create_generation_run(
        db_session,
        sources,
        operation_type="revision_sheet",
    )

    assert run.id is not None
    assert run.status == "queued"
    assert run.operation_type == "revision_sheet"
    assert run.subsection_id == subsection.id

    associations = db_session.scalars(
        select(GenerationRunSubsectionVersion).where(
            GenerationRunSubsectionVersion.generation_run_id == run.id
        )
    ).all()

    assert len(associations) == 1
    assert associations[0].subsection_version_id == (
        sources[0].subsection_version_id
    )
    assert associations[0].position == 1


def test_create_generation_run_with_multiple_sources(
    db_session: Session,
) -> None:
    from api.services.generation.runs import create_generation_run
    from api.services.generation.sources import get_validated_sources

    _, child, subsections = create_generation_context(db_session)
    first, second = subsections

    sources = get_validated_sources(
        db_session,
        child.id,
        [second.id, first.id],
    )

    run = create_generation_run(
        db_session,
        sources,
        operation_type="exercise_set",
    )

    assert run.status == "queued"
    assert run.operation_type == "exercise_set"
    assert run.subsection_id is None

    associations = db_session.scalars(
        select(GenerationRunSubsectionVersion)
        .where(
            GenerationRunSubsectionVersion.generation_run_id == run.id
        )
        .order_by(GenerationRunSubsectionVersion.position)
    ).all()

    assert len(associations) == 2
    assert associations[0].subsection_version_id == (
        sources[0].subsection_version_id
    )
    assert associations[1].subsection_version_id == (
        sources[1].subsection_version_id
    )
    assert [item.position for item in associations] == [1, 2]



def test_create_generation_run_rejects_empty_sources(
    db_session: Session,
) -> None:
    from api.services.generation.runs import create_generation_run

    with pytest.raises(ValueError, match="At least one"):
        create_generation_run(
            db_session,
            [],
            operation_type="revision_sheet",
        )


def test_create_generation_run_rejects_blank_operation_type(
    db_session: Session,
) -> None:
    from api.services.generation.runs import create_generation_run

    _, child, subsections = create_generation_context(db_session)

    from api.services.generation.sources import get_validated_sources

    sources = get_validated_sources(
        db_session,
        child.id,
        [subsections[0].id],
    )

    with pytest.raises(ValueError, match="Operation type"):
        create_generation_run(
            db_session,
            sources,
            operation_type="   ",
        )


def test_create_generation_run_does_not_commit_transaction(
    db_session: Session,
) -> None:
    from api.services.generation.runs import create_generation_run
    from api.services.generation.sources import get_validated_sources

    _, child, subsections = create_generation_context(db_session)

    sources = get_validated_sources(
        db_session,
        child.id,
        [subsections[0].id],
    )

    run = create_generation_run(
        db_session,
        sources,
        operation_type="revision_sheet",
    )

    run_id = run.id
    db_session.rollback()

    persisted_run = db_session.get(GenerationRun, run_id)
    assert persisted_run is None


def test_claim_next_generation_run(
    db_session: Session,
) -> None:
    from api.services.generation.queue import claim_next_generation_run

    run = GenerationRun(
        operation_type="revision_sheet",
        status="queued",
    )
    db_session.add(run)
    db_session.flush()

    claimed = claim_next_generation_run(
        db_session,
        worker_id="worker-test-1",
        lease_duration_seconds=300,
    )

    assert claimed is not None
    assert claimed.id == run.id
    assert claimed.status == "running"
    assert claimed.attempt_count == 1
    assert claimed.max_attempts == 3
    assert claimed.worker_id == "worker-test-1"
    assert claimed.started_at is not None
    assert claimed.heartbeat_at is not None
    assert claimed.lease_expires_at is not None
    assert (
        claimed.lease_expires_at - claimed.heartbeat_at
        == timedelta(seconds=300)
    )


def test_claim_next_generation_run_returns_none_when_queue_is_empty(
    db_session: Session,
) -> None:
    from api.services.generation.queue import claim_next_generation_run

    claimed = claim_next_generation_run(
        db_session,
        worker_id="worker-test-1",
    )

    assert claimed is None


def test_claim_next_generation_run_respects_attempt_limit(
    db_session: Session,
) -> None:
    from api.services.generation.queue import claim_next_generation_run

    run = GenerationRun(
        operation_type="revision_sheet",
        status="queued",
        attempt_count=3,
        max_attempts=3,
    )
    db_session.add(run)
    db_session.flush()

    claimed = claim_next_generation_run(
        db_session,
        worker_id="worker-test-1",
    )

    assert claimed is None

    db_session.refresh(run)
    assert run.status == "queued"
    assert run.attempt_count == 3
    assert run.worker_id is None


def test_claim_next_generation_run_does_not_commit_transaction(
    db_session: Session,
) -> None:
    from api.services.generation.queue import claim_next_generation_run

    run = GenerationRun(
        operation_type="revision_sheet",
        status="queued",
    )
    db_session.add(run)
    db_session.flush()

    savepoint = db_session.begin_nested()

    claimed = claim_next_generation_run(
        db_session,
        worker_id="worker-test-1",
        lease_duration_seconds=300,
    )

    assert claimed is not None
    assert claimed.status == "running"

    savepoint.rollback()

    db_session.refresh(run)

    assert run.status == "queued"
    assert run.attempt_count == 0
    assert run.worker_id is None


def test_claim_next_generation_run_skips_locked_run(
    db_session: Session,
) -> None:
    from sqlalchemy import create_engine

    from api.services.generation.queue import claim_next_generation_run

    engine = create_engine(db_session.get_bind().engine.url)

    try:
        # Création du run dans une transaction indépendante et validée.
        with Session(engine) as setup_session:
            run = GenerationRun(
                operation_type="revision_sheet",
                status="queued",
            )
            setup_session.add(run)
            setup_session.commit()
            run_id = run.id

        # Deux workers avec deux connexions indépendantes.
        with Session(engine) as worker_1, Session(engine) as worker_2:
            try:
                claimed = claim_next_generation_run(
                    worker_1,
                    worker_id="worker-1",
                    lease_duration_seconds=300,
                )

                assert claimed is not None
                assert claimed.id == run_id
                assert claimed.status == "running"

                # Le premier worker conserve son verrou.
                skipped = claim_next_generation_run(
                    worker_2,
                    worker_id="worker-2",
                    lease_duration_seconds=300,
                )

                assert skipped is None

                worker_1.commit()
            finally:
                worker_1.rollback()
                worker_2.rollback()

        # Nettoyage du run créé pour ce test.
        with Session(engine) as cleanup_session:
            cleanup_run = cleanup_session.get(GenerationRun, run_id)
            if cleanup_run is not None:
                cleanup_session.delete(cleanup_run)
                cleanup_session.commit()

    finally:
        engine.dispose()


def test_recover_expired_run_requeues_when_attempts_remain(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import recover_expired_generation_runs

    now = datetime.now(UTC)

    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-crashed",
        heartbeat_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    recovered = recover_expired_generation_runs(db_session, now=now)

    assert recovered == 1
    assert run.status == "queued"
    assert run.worker_id is None
    assert run.heartbeat_at is None
    assert run.lease_expires_at is None
    assert run.finished_at is None


def test_recover_expired_run_fails_when_attempt_limit_reached(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import recover_expired_generation_runs

    now = datetime.now(UTC)

    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=3,
        max_attempts=3,
        worker_id="worker-crashed",
        heartbeat_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    recovered = recover_expired_generation_runs(db_session, now=now)

    assert recovered == 1
    assert run.status == "failed"
    assert run.finished_at == now
    assert run.worker_id is None
    assert run.heartbeat_at is None
    assert run.lease_expires_at is None


def test_recover_expired_runs_ignores_active_lease(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import recover_expired_generation_runs

    now = datetime.now(UTC)

    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-active",
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    recovered = recover_expired_generation_runs(db_session, now=now)

    assert recovered == 0
    assert run.status == "running"
    assert run.worker_id == "worker-active"



def test_lock_generation_run_for_worker_accepts_current_owner(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import lock_generation_run_for_worker

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=2,
        max_attempts=3,
        worker_id="worker-current",
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    locked = lock_generation_run_for_worker(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=2,
        now=now,
    )

    assert locked.id == run.id
    assert locked.status == "running"


def test_lock_generation_run_for_worker_rejects_wrong_worker(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import (
        GenerationRunOwnershipError,
        lock_generation_run_for_worker,
    )

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-current",
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    with pytest.raises(GenerationRunOwnershipError):
        lock_generation_run_for_worker(
            db_session,
            run_id=run.id,
            worker_id="worker-old",
            attempt_count=1,
            now=now,
        )


def test_lock_generation_run_for_worker_rejects_old_attempt(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import (
        GenerationRunOwnershipError,
        lock_generation_run_for_worker,
    )

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=2,
        max_attempts=3,
        worker_id="worker-current",
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    with pytest.raises(GenerationRunOwnershipError):
        lock_generation_run_for_worker(
            db_session,
            run_id=run.id,
            worker_id="worker-current",
            attempt_count=1,
            now=now,
        )


def test_lock_generation_run_for_worker_rejects_expired_lease(
    db_session: Session,
) -> None:
    
    from api.services.generation.queue import (
        GenerationRunOwnershipError,
        lock_generation_run_for_worker,
    )

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-current",
        lease_expires_at=now - timedelta(seconds=1),
    )
    db_session.add(run)
    db_session.flush()

    with pytest.raises(GenerationRunOwnershipError):
        lock_generation_run_for_worker(
            db_session,
            run_id=run.id,
            worker_id="worker-current",
            attempt_count=1,
            now=now,
        )



def test_complete_generation_run_success(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import complete_generation_run

    now = datetime.now(UTC)
    started_at = now - timedelta(seconds=12)

    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-current",
        started_at=started_at,
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    completed = complete_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=1,
        input_tokens=1500,
        output_tokens=800,
        estimated_cost_eur=0.002,
        now=now,
    )

    assert completed.id == run.id
    assert completed.status == "succeeded"
    assert completed.finished_at == now
    assert completed.duration_ms == 12_000

    assert completed.input_tokens == 1500
    assert completed.output_tokens == 800
    assert completed.estimated_cost_eur == 0.002

    assert completed.worker_id is None
    assert completed.heartbeat_at is None
    assert completed.lease_expires_at is None



def test_old_worker_cannot_complete_reclaimed_run(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import (
        GenerationRunOwnershipError,
        claim_next_generation_run,
        complete_generation_run,
        recover_expired_generation_runs,
    )

    now = datetime.now(UTC)

    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-A",
        started_at=now - timedelta(minutes=10),
        heartbeat_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    run_id = run.id

    recovered = recover_expired_generation_runs(
        db_session,
        now=now,
    )
    assert recovered == 1

    reclaimed = claim_next_generation_run(
        db_session,
        worker_id="worker-B",
        lease_duration_seconds=300,
    )

    assert reclaimed is not None
    assert reclaimed.id == run_id
    assert reclaimed.attempt_count == 2
    assert reclaimed.worker_id == "worker-B"

    with pytest.raises(GenerationRunOwnershipError):
        complete_generation_run(
            db_session,
            run_id=run_id,
            worker_id="worker-A",
            attempt_count=1,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=0.001,
        )

    db_session.refresh(run)

    assert run.status == "running"
    assert run.worker_id == "worker-B"
    assert run.attempt_count == 2
    assert run.finished_at is None



def test_heartbeat_generation_run_renews_lease(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import heartbeat_generation_run

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=2,
        max_attempts=3,
        worker_id="worker-current",
        started_at=now - timedelta(minutes=1),
        heartbeat_at=now - timedelta(seconds=30),
        lease_expires_at=now + timedelta(seconds=30),
    )
    db_session.add(run)
    db_session.flush()

    renewed = heartbeat_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=2,
        lease_duration_seconds=300,
        now=now,
    )

    assert renewed.status == "running"
    assert renewed.worker_id == "worker-current"
    assert renewed.attempt_count == 2
    assert renewed.heartbeat_at == now
    assert renewed.lease_expires_at == now + timedelta(seconds=300)



def test_fail_generation_run_requeues_retryable_error(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import fail_generation_run

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-current",
        started_at=now - timedelta(seconds=20),
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    failed = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=1,
        error_code="provider_timeout",
        retryable=True,
        now=now,
    )

    assert failed.status == "queued"
    assert failed.error_code == "provider_timeout"
    assert failed.finished_at is None
    assert failed.worker_id is None
    assert failed.heartbeat_at is None
    assert failed.lease_expires_at is None
    assert failed.started_at is None



def test_fail_generation_run_fails_when_retry_limit_reached(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import fail_generation_run

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=3,
        max_attempts=3,
        worker_id="worker-current",
        started_at=now - timedelta(seconds=20),
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    failed = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=3,
        error_code="provider_timeout",
        retryable=True,
        now=now,
    )

    assert failed.status == "failed"
    assert failed.error_code == "provider_timeout"
    assert failed.finished_at == now
    assert failed.worker_id is None
    assert failed.heartbeat_at is None
    assert failed.lease_expires_at is None
    assert failed.started_at is None



def test_fail_generation_run_rejects_non_retryable_error(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import fail_generation_run

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-current",
        started_at=now - timedelta(seconds=20),
        heartbeat_at=now,
        lease_expires_at=now + timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    failed = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-current",
        attempt_count=1,
        error_code="invalid_generation_output",
        retryable=False,
        now=now,
    )

    assert failed.status == "failed"
    assert failed.error_code == "invalid_generation_output"
    assert failed.finished_at == now
    assert failed.worker_id is None
    assert failed.heartbeat_at is None
    assert failed.lease_expires_at is None
    assert failed.started_at is None



def test_old_worker_cannot_fail_reclaimed_run(
    db_session: Session,
) -> None:
    from datetime import UTC, datetime, timedelta

    from api.services.generation.queue import (
        GenerationRunOwnershipError,
        claim_next_generation_run,
        fail_generation_run,
        recover_expired_generation_runs,
    )

    now = datetime.now(UTC)
    run = GenerationRun(
        operation_type="revision_sheet",
        status="running",
        attempt_count=1,
        max_attempts=3,
        worker_id="worker-A",
        started_at=now - timedelta(minutes=10),
        heartbeat_at=now - timedelta(minutes=10),
        lease_expires_at=now - timedelta(minutes=5),
    )
    db_session.add(run)
    db_session.flush()

    recovered = recover_expired_generation_runs(db_session, now=now)
    assert recovered == 1

    reclaimed = claim_next_generation_run(
        db_session,
        worker_id="worker-B",
        lease_duration_seconds=300,
    )

    assert reclaimed is not None
    assert reclaimed.attempt_count == 2

    with pytest.raises(GenerationRunOwnershipError):
        fail_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-A",
            attempt_count=1,
            error_code="provider_timeout",
            retryable=True,
            now=now,
        )

    db_session.refresh(run)

    assert run.status == "running"
    assert run.worker_id == "worker-B"
    assert run.attempt_count == 2
    assert run.finished_at is None