
"""Dependency wiring for the standalone generation worker."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any, TypeVar

from api.services.generation.queue import (
    claim_next_generation_run,
    complete_generation_run,
    fail_generation_run,
    heartbeat_generation_run,
    recover_expired_generation_runs,
)
from core.database import SessionLocal, engine
from worker.config import WorkerSettings, worker_settings
from worker.contracts import ClaimedGenerationRun
from worker.runner import run_worker

T = TypeVar("T")

GenerationHandler = Callable[[Any], Awaitable[Any]]


def _execute_transaction(
    operation: Callable[..., T],
    *args: Any,
    **kwargs: Any,
) -> T:
    """Execute one synchronous database operation in its own transaction."""

    with SessionLocal() as db:
        try:
            result = operation(db, *args, **kwargs)
            db.commit()
            return result
        except Exception:
            db.rollback()
            raise


def _recover_runs() -> int:
    return _execute_transaction(recover_expired_generation_runs)


def _claim_run(
    worker_id: str,
    lease_duration_seconds: int,
) -> ClaimedGenerationRun | None:
    with SessionLocal() as db:
        try:
            run = claim_next_generation_run(
                db,
                worker_id=worker_id,
                lease_duration_seconds=lease_duration_seconds,
            )

            if run is None:
                db.commit()
                return None

            claimed_run = ClaimedGenerationRun(
                id=run.id,
                worker_id=run.worker_id,
                attempt_count=run.attempt_count,
                operation_type=run.operation_type,
                request_payload=dict(run.request_payload),
            )

            db.commit()
            return claimed_run

        except Exception:
            db.rollback()
            raise


def _heartbeat_run(
    *,
    run_id: Any,
    worker_id: str,
    attempt_count: int,
    lease_duration_seconds: int,
) -> Any:
    return _execute_transaction(
        heartbeat_generation_run,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        lease_duration_seconds=lease_duration_seconds,
    )


def _complete_run(
    *,
    run_id: Any,
    worker_id: str,
    attempt_count: int,
    input_tokens: int,
    output_tokens: int,
    estimated_cost_eur: float | None,
) -> Any:
    return _execute_transaction(
        complete_generation_run,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        input_tokens=input_tokens,
        output_tokens=output_tokens,
        estimated_cost_eur=estimated_cost_eur,
    )


def _fail_run(
    *,
    run_id: Any,
    worker_id: str,
    attempt_count: int,
    error_code: str,
    retryable: bool,
) -> Any:
    return _execute_transaction(
        fail_generation_run,
        run_id=run_id,
        worker_id=worker_id,
        attempt_count=attempt_count,
        error_code=error_code,
        retryable=retryable,
    )


def build_worker(
    handle_run: GenerationHandler | None = None,
    *,
    settings: WorkerSettings = worker_settings,
) -> tuple[
    Callable[[asyncio.Event], Awaitable[None]],
    Callable[[], Awaitable[None]],
]:
    """Build the worker and its asynchronous shutdown callback.

    The generation handler is injected to keep infrastructure independent
    from the provider-specific generation implementation.
    """

    if handle_run is None:
        raise RuntimeError(
            "No generation handler configured. "
            "Implement and inject the generation handler before starting "
            "the worker."
        )

    async def worker(stop_event: asyncio.Event) -> None:
        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=_claim_run,
            recover_runs=_recover_runs,
            heartbeat_run=_heartbeat_run,
            complete_run=_complete_run,
            fail_run=_fail_run,
            handle_run=handle_run,
        )

    async def shutdown() -> None:
        await asyncio.to_thread(engine.dispose)

    return worker, shutdown
