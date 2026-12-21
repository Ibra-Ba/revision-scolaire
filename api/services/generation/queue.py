
"""PostgreSQL-backed queue for generation runs."""

import math
from datetime import UTC, datetime, timedelta
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.orm import Session

from api.models import GenerationRun


def claim_next_generation_run(
    db: Session,
    worker_id: str,
    lease_duration_seconds: int = 300,
) -> GenerationRun | None:
    """Atomically claim the oldest available generation run."""

    if not worker_id.strip():
        raise ValueError("Worker ID cannot be blank.")

    if lease_duration_seconds <= 0:
        raise ValueError("Lease duration must be positive.")

    run = db.scalar(
        select(GenerationRun)
        .where(
            GenerationRun.status == "queued",
            GenerationRun.attempt_count < GenerationRun.max_attempts,
        )
        .order_by(
            GenerationRun.created_at.asc(),
            GenerationRun.id.asc(),
        )
        .with_for_update(skip_locked=True)
        .limit(1)
    )

    if run is None:
        return None

    now = datetime.now(UTC)

    run.status = "running"
    run.attempt_count += 1
    run.worker_id = worker_id
    run.started_at = now
    run.heartbeat_at = now
    run.lease_expires_at = now + timedelta(
        seconds=lease_duration_seconds
    )
    run.finished_at = None
    run.error_code = None

    db.flush()

    return run



def recover_expired_generation_runs(
    db: Session,
    *,
    now: datetime | None = None,
) -> int:
    """Recover generation runs whose worker lease has expired."""

    recovery_time = now or datetime.now(UTC)

    expired_runs = db.scalars(
        select(GenerationRun)
        .where(
            GenerationRun.status == "running",
            GenerationRun.lease_expires_at.is_not(None),
            GenerationRun.lease_expires_at <= recovery_time,
        )
        .order_by(
            GenerationRun.lease_expires_at.asc(),
            GenerationRun.id.asc(),
        )
        .with_for_update(skip_locked=True)
    ).all()

    recovered_count = 0

    for run in expired_runs:
        if run.attempt_count < run.max_attempts:
            run.status = "queued"
            run.finished_at = None
            run.error_code = None
        else:
            run.status = "failed"
            run.finished_at = recovery_time
            run.error_code = "worker_lease_expired"

        run.worker_id = None
        run.heartbeat_at = None
        run.lease_expires_at = None
        run.started_at = None

        recovered_count += 1

    db.flush()

    return recovered_count


class GenerationRunOwnershipError(RuntimeError):
    """Raised when a worker no longer owns a generation run."""


def lock_generation_run_for_worker(
    db: Session,
    *,
    run_id: UUID,
    worker_id: str,
    attempt_count: int,
    now: datetime | None = None,
) -> GenerationRun:
    """Lock a generation run and verify the worker's ownership."""

    if not worker_id.strip():
        raise ValueError("Worker ID cannot be blank.")

    if attempt_count <= 0:
        raise ValueError("Attempt count must be positive.")

    current_time = now or datetime.now(UTC)

    run = db.scalar(
        select(GenerationRun)
        .where(GenerationRun.id == run_id)
        .with_for_update()
    )

    if run is None:
        raise GenerationRunOwnershipError(
            "Generation run does not exist."
        )

    if (
        run.status != "running"
        or run.worker_id != worker_id
        or run.attempt_count != attempt_count
        or run.lease_expires_at is None
        or run.lease_expires_at <= current_time
    ):
        raise GenerationRunOwnershipError(
            "Worker no longer owns this generation run."
        )

    return run



def complete_generation_run(
    db: Session,
    *,
    run_id: UUID,
    worker_id: str,
    attempt_count: int,
    input_tokens: int,
    output_tokens: int,
    estimated_cost_eur: float | None,
    now: datetime | None = None,
) -> GenerationRun:
    """Mark a generation run as successfully completed."""

    completion_time = now or datetime.now(UTC)

    if type(input_tokens) is not int:
        raise TypeError("input_tokens must be an integer.")

    if type(output_tokens) is not int:
        raise TypeError("output_tokens must be an integer.")

    if input_tokens < 0 or output_tokens < 0:
        raise ValueError("Token counts cannot be negative.")

    if estimated_cost_eur is not None:
        if isinstance(estimated_cost_eur, bool) or not isinstance(
            estimated_cost_eur, (int, float)
        ):
            raise TypeError("estimated_cost_eur must be a number or None.")

        if not math.isfinite(estimated_cost_eur):
            raise ValueError("estimated_cost_eur must be finite.")

        if estimated_cost_eur < 0:
            raise ValueError("Estimated cost cannot be negative.")
    run = lock_generation_run_for_worker(
        db,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        now=completion_time,
    )

    if run.started_at is None:
        raise ValueError("Generation run has no start time.")

    run.status = "succeeded"
    run.finished_at = completion_time
    run.duration_ms = int(
        (completion_time - run.started_at).total_seconds() * 1000
    )
    run.input_tokens = input_tokens
    run.output_tokens = output_tokens
    run.estimated_cost_eur = estimated_cost_eur

    run.worker_id = None
    run.heartbeat_at = None
    run.lease_expires_at = None
    run.error_code = None

    db.flush()

    return run



def heartbeat_generation_run(
    db: Session,
    *,
    run_id: UUID,
    worker_id: str,
    attempt_count: int,
    lease_duration_seconds: int = 300,
    now: datetime | None = None,
) -> GenerationRun:
    """Renew the lease of a generation run owned by the worker."""

    if lease_duration_seconds <= 0:
        raise ValueError("Lease duration must be positive.")

    heartbeat_time = now or datetime.now(UTC)

    run = lock_generation_run_for_worker(
        db,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        now=heartbeat_time,
    )

    run.heartbeat_at = heartbeat_time
    run.lease_expires_at = heartbeat_time + timedelta(
        seconds=lease_duration_seconds
    )

    db.flush()

    return run



def fail_generation_run(
    db: Session,
    *,
    run_id: UUID,
    worker_id: str,
    attempt_count: int,
    error_code: str,
    retryable: bool,
    now: datetime | None = None,
) -> GenerationRun:
    """Record a failed attempt and optionally requeue the generation run."""

    if not error_code.strip():
        raise ValueError("Error code cannot be blank.")

    failure_time = now or datetime.now(UTC)

    run = lock_generation_run_for_worker(
        db,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        now=failure_time,
    )

    if run.started_at is not None:
        run.duration_ms = int(
            (failure_time - run.started_at).total_seconds() * 1000
        )

    can_retry = retryable and run.attempt_count < run.max_attempts

    if can_retry:
        run.status = "queued"
        run.finished_at = None
    else:
        run.status = "failed"
        run.finished_at = failure_time

    run.error_code = error_code
    run.worker_id = None
    run.heartbeat_at = None
    run.lease_expires_at = None
    run.started_at = None

    db.flush()

    return run


