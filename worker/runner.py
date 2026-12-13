
"""Asynchronous orchestration of PostgreSQL-backed generation runs."""

import asyncio
from collections.abc import Awaitable, Callable
from typing import Any

from api.services.generation.queue import GenerationRunOwnershipError
from worker.config import WorkerSettings


async def _heartbeat_loop(
    *,
    settings: WorkerSettings,
    run: Any,
    heartbeat_run: Callable[..., Any],
    sleep: Callable[[float], Awaitable[None]],
) -> None:
    """Renew the lease periodically while a generation is running."""

    while True:
        await sleep(settings.heartbeat_interval_seconds)

        await asyncio.to_thread(
            heartbeat_run,
            run_id=run.id,
            worker_id=run.worker_id,
            attempt_count=run.attempt_count,
            lease_duration_seconds=settings.lease_duration_seconds,
        )


async def _handle_run_with_heartbeat(
    *,
    settings: WorkerSettings,
    run: Any,
    heartbeat_run: Callable[..., Any],
    handle_run: Callable[[Any], Awaitable[Any]],
    sleep: Callable[[float], Awaitable[None]],
) -> Any:
    """Execute a handler while independently renewing its lease."""

    handler_task = asyncio.create_task(handle_run(run))

    heartbeat_task = asyncio.create_task(
        _heartbeat_loop(
            settings=settings,
            run=run,
            heartbeat_run=heartbeat_run,
            sleep=sleep,
        )
    )

    try:
        done, _ = await asyncio.wait(
            {handler_task, heartbeat_task},
            return_when=asyncio.FIRST_COMPLETED,
        )

        if heartbeat_task in done:
            heartbeat_task.result()
            raise RuntimeError("Heartbeat task stopped unexpectedly.")

        return handler_task.result()

    finally:
        if not heartbeat_task.done():
            heartbeat_task.cancel()

        if not handler_task.done():
            handler_task.cancel()

        await asyncio.gather(
            heartbeat_task,
            handler_task,
            return_exceptions=True,
        )


async def run_worker(
    *,
    settings: WorkerSettings,
    stop_event: asyncio.Event,
    claim_run: Callable[..., Any],
    recover_runs: Callable[..., Any],
    heartbeat_run: Callable[..., Any],
    complete_run: Callable[..., Any],
    fail_run: Callable[..., Any],
    handle_run: Callable[[Any], Awaitable[Any]],
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> None:
    """Run the worker loop until a graceful stop is requested."""

    loop = asyncio.get_running_loop()
    next_recovery_at = 0.0

    while not stop_event.is_set():
        current_time = loop.time()

        if current_time >= next_recovery_at:
            await asyncio.to_thread(recover_runs)

            next_recovery_at = (
                loop.time() + settings.recovery_interval_seconds
            )

        if stop_event.is_set():
            break

        run = await asyncio.to_thread(
            claim_run,
            settings.worker_id,
            settings.lease_duration_seconds,
        )

        if run is None:
            await sleep(settings.poll_interval_seconds)
            continue

        try:
            result = await _handle_run_with_heartbeat(
                settings=settings,
                run=run,
                heartbeat_run=heartbeat_run,
                handle_run=handle_run,
                sleep=sleep,
            )

        except GenerationRunOwnershipError:
            # The worker lost ownership. Do not attempt to finalize the run.
            continue

        except Exception as exc:  # noqa: BLE001
            error_code = getattr(
                exc,
                "error_code",
                "generation_handler_error",
            )
            retryable = bool(getattr(exc, "retryable", False))

            await asyncio.to_thread(
                fail_run,
                run_id=run.id,
                worker_id=run.worker_id,
                attempt_count=run.attempt_count,
                error_code=error_code,
                retryable=retryable,
            )

        else:
            await asyncio.to_thread(
                complete_run,
                run_id=run.id,
                worker_id=run.worker_id,
                attempt_count=run.attempt_count,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
                estimated_cost_eur=result.estimated_cost_eur,
            )
