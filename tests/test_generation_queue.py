
"""Tests for the PostgreSQL-backed generation queue."""

import math
from datetime import UTC, datetime, timedelta

from api.models.monitoring import GenerationRun
from api.services.generation.queue import (
    GenerationRunOwnershipError,
    claim_next_generation_run,
    complete_generation_run,
    fail_generation_run,
    heartbeat_generation_run,
    recover_expired_generation_runs,
)


def create_generation_run(
    db_session,
    *,
    created_at: datetime,
    max_attempts: int = 3,
    attempt_count: int = 0,
    status: str = "queued",
) -> GenerationRun:
    """Create and persist a generation run for queue tests."""

    run = GenerationRun(
        operation_type="revision_sheet",
        status=status,
        created_at=created_at,
        max_attempts=max_attempts,
        attempt_count=attempt_count,
        request_payload={"scope": "subsections"},
    )

    db_session.add(run)
    db_session.flush()

    return run


def test_claim_next_generation_run_claims_oldest_queued_run(
    db_session,
) -> None:
    now = datetime.now(UTC)

    oldest_run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=10),
    )

    create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None
    assert claimed_run.id == oldest_run.id
    assert claimed_run.status == "running"
    assert claimed_run.attempt_count == 1
    assert claimed_run.worker_id == "worker-test"
    assert claimed_run.started_at is not None
    assert claimed_run.heartbeat_at is not None
    assert claimed_run.lease_expires_at is not None
    assert claimed_run.lease_expires_at > claimed_run.started_at



def test_claim_next_generation_run_skips_exhausted_runs(
    db_session,
) -> None:
    now = datetime.now(UTC)

    exhausted_run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=10),
        max_attempts=3,
        attempt_count=3,
    )

    available_run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
        max_attempts=3,
        attempt_count=1,
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None
    assert claimed_run.id == available_run.id
    assert claimed_run.id != exhausted_run.id
    assert claimed_run.attempt_count == 2

    db_session.refresh(exhausted_run)
    assert exhausted_run.status == "queued"
    assert exhausted_run.attempt_count == 3



def test_heartbeat_generation_run_renews_lease(db_session) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None
    original_lease = claimed_run.lease_expires_at

    heartbeat_time = now + timedelta(seconds=30)

    renewed_run = heartbeat_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-test",
        attempt_count=1,
        lease_duration_seconds=600,
        now=heartbeat_time,
    )

    assert renewed_run.id == run.id
    assert renewed_run.heartbeat_at == heartbeat_time
    assert renewed_run.lease_expires_at == (
        heartbeat_time + timedelta(seconds=600)
    )
    assert renewed_run.lease_expires_at > original_lease



import pytest


def test_heartbeat_rejects_wrong_worker(db_session) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claim_next_generation_run(
        db_session,
        worker_id="worker-original",
        lease_duration_seconds=300,
    )

    with pytest.raises(GenerationRunOwnershipError):
        heartbeat_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-other",
            attempt_count=1,
            lease_duration_seconds=600,
            now=now,
        )

    db_session.refresh(run)

    assert run.worker_id == "worker-original"
    assert run.status == "running"


def test_heartbeat_rejects_expired_lease(db_session) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claim_next_generation_run(
        db_session,
        worker_id="worker-original",
        lease_duration_seconds=10,
    )

    with pytest.raises(GenerationRunOwnershipError):
        heartbeat_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-original",
            attempt_count=1,
            lease_duration_seconds=600,
            now=now + timedelta(seconds=11),
        )

    db_session.refresh(run)

    assert run.status == "running"
    assert run.worker_id == "worker-original"



def test_fail_generation_run_requeues_retryable_error(
    db_session,
) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
        max_attempts=3,
    )

    claimed_run = claim_next_generation_run(
    db_session,
    worker_id="worker-test",
    lease_duration_seconds=300,
    )
    assert claimed_run is not None

    failure_time = claimed_run.started_at + timedelta(seconds=1)

    failed_run = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-test",
        attempt_count=1,
        error_code="GEMINI_RATE_LIMIT",
        retryable=True,
        now=failure_time,
    )

    assert failed_run.status == "queued"
    assert failed_run.finished_at is None
    assert failed_run.error_code == "GEMINI_RATE_LIMIT"
    assert failed_run.attempt_count == 1
    assert failed_run.worker_id is None
    assert failed_run.heartbeat_at is None
    assert failed_run.lease_expires_at is None
    assert failed_run.started_at is None


def test_fail_generation_run_marks_non_retryable_error_as_failed(
    db_session,
) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
        max_attempts=3,
    )

    claimed_run = claim_next_generation_run(
    db_session,
    worker_id="worker-test",
    lease_duration_seconds=300,
    )
    assert claimed_run is not None

    failure_time = claimed_run.started_at + timedelta(seconds=1)

    failed_run = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-test",
        attempt_count=1,
        error_code="GEMINI_API_ERROR",
        retryable=False,
        now=failure_time,
    )

    assert failed_run.status == "failed"
    assert failed_run.finished_at == failure_time
    assert failed_run.error_code == "GEMINI_API_ERROR"
    assert failed_run.attempt_count == 1
    assert failed_run.worker_id is None
    assert failed_run.heartbeat_at is None
    assert failed_run.lease_expires_at is None
    assert failed_run.started_at is None



def test_fail_generation_run_marks_exhausted_retries_as_failed(
    db_session,
) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
        max_attempts=2,
        attempt_count=1,
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None
    assert claimed_run.attempt_count == 2

    failure_time = claimed_run.started_at + timedelta(seconds=1)

    failed_run = fail_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-test",
        attempt_count=2,
        error_code="GEMINI_RATE_LIMIT",
        retryable=True,
        now=failure_time,
    )

    assert failed_run.status == "failed"
    assert failed_run.finished_at == failure_time
    assert failed_run.error_code == "GEMINI_RATE_LIMIT"
    assert failed_run.attempt_count == 2
    assert failed_run.worker_id is None
    assert failed_run.lease_expires_at is None



def test_recover_expired_run_requeues_when_attempts_remain(
    db_session,
) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=10,
    )

    assert claimed_run is not None
    assert claimed_run.attempt_count == 1

    recovery_time = claimed_run.lease_expires_at + timedelta(seconds=1)

    recovered_count = recover_expired_generation_runs(
        db_session,
        now=recovery_time,
    )

    assert recovered_count == 1
    assert run.status == "queued"
    assert run.attempt_count == 1
    assert run.worker_id is None
    assert run.started_at is None
    assert run.heartbeat_at is None
    assert run.lease_expires_at is None
    assert run.finished_at is None
    assert run.error_code is None



def test_recover_expired_run_marks_exhausted_run_as_failed(
    db_session,
) -> None:
    now = datetime.now(UTC)

    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
        max_attempts=1,
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=10,
    )

    assert claimed_run is not None
    assert claimed_run.attempt_count == 1

    recovery_time = claimed_run.lease_expires_at + timedelta(seconds=1)

    recovered_count = recover_expired_generation_runs(
        db_session,
        now=recovery_time,
    )

    assert recovered_count == 1
    assert run.status == "failed"
    assert run.finished_at == recovery_time
    assert run.error_code == "worker_lease_expired"
    assert run.attempt_count == 1
    assert run.worker_id is None
    assert run.started_at is None
    assert run.heartbeat_at is None
    assert run.lease_expires_at is None


def test_complete_generation_run_marks_run_as_succeeded(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    completion_time = claimed_run.started_at + timedelta(seconds=2)

    complete_generation_run(
        db_session,
        run_id=run.id,
        worker_id="worker-test",
        attempt_count=claimed_run.attempt_count,
        input_tokens=1200,
        output_tokens=450,
        estimated_cost_eur=0.001,
        now=completion_time,
    )

    assert run.status == "succeeded"
    assert run.finished_at == completion_time
    assert run.duration_ms == 2000
    assert run.input_tokens == 1200
    assert run.output_tokens == 450
    assert run.estimated_cost_eur == 0.001
    assert run.worker_id is None
    assert run.heartbeat_at is None
    assert run.lease_expires_at is None
    assert run.error_code is None


def test_complete_generation_run_rejects_negative_input_tokens(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(ValueError, match="Token counts cannot be negative"):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count,
            input_tokens=-1,
            output_tokens=100,
            estimated_cost_eur=None,
            now=claimed_run.started_at + timedelta(seconds=1),
        )

    assert run.status == "running"
    assert run.worker_id == "worker-test"


def test_complete_generation_run_rejects_wrong_worker(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-owner",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(GenerationRunOwnershipError):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-intruder",
            attempt_count=claimed_run.attempt_count,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=None,
        )

    assert run.status == "running"
    assert run.worker_id == "worker-owner"


def test_complete_generation_run_rejects_expired_lease(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=10,
    )

    assert claimed_run is not None

    expired_time = claimed_run.lease_expires_at + timedelta(seconds=1)

    with pytest.raises(GenerationRunOwnershipError):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=None,
            now=expired_time,
        )

    assert run.status == "running"
    assert run.worker_id == "worker-test"


def test_complete_generation_run_rejects_wrong_attempt_count(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(GenerationRunOwnershipError):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count + 1,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=None,
        )

    assert run.status == "running"
    assert run.attempt_count == claimed_run.attempt_count


def test_complete_generation_run_rejects_negative_estimated_cost(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(ValueError, match="Estimated cost cannot be negative"):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=-0.01,
        )

    assert run.status == "running"


def test_complete_generation_run_rejects_nan_estimated_cost(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(ValueError):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=math.nan,
        )

    assert run.status == "running"


def test_complete_generation_run_rejects_infinite_estimated_cost(db_session) -> None:
    now = datetime.now(UTC)
    run = create_generation_run(
        db_session,
        created_at=now - timedelta(minutes=5),
    )

    claimed_run = claim_next_generation_run(
        db_session,
        worker_id="worker-test",
        lease_duration_seconds=300,
    )

    assert claimed_run is not None

    with pytest.raises(ValueError):
        complete_generation_run(
            db_session,
            run_id=run.id,
            worker_id="worker-test",
            attempt_count=claimed_run.attempt_count,
            input_tokens=100,
            output_tokens=50,
            estimated_cost_eur=math.inf,
        )

    assert run.status == "running"