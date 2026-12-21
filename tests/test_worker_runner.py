
import asyncio
from dataclasses import dataclass
from uuid import uuid4

import pytest

from api.services.generation.queue import GenerationRunOwnershipError
from worker.config import WorkerSettings
from worker.runner import run_worker


@dataclass(frozen=True)
class FakeGenerationResult:
    input_tokens: int = 100
    output_tokens: int = 50
    estimated_cost_eur: float = 0.001


@dataclass(frozen=True)
class FakeGenerationRun:
    id: object
    attempt_count: int
    worker_id: str
    operation_type: str = "revision_sheet"
    request_payload: dict | None = None


def make_settings() -> WorkerSettings:
    return WorkerSettings.from_env(
        {
            "WORKER_POLL_INTERVAL_SECONDS": "5",
            "WORKER_LEASE_DURATION_SECONDS": "300",
            "WORKER_HEARTBEAT_INTERVAL_SECONDS": "60",
            "WORKER_RECOVERY_INTERVAL_SECONDS": "30",
        }
    )


def make_run(
    worker_id: str = "worker-test",
    attempt_count: int = 1,
) -> FakeGenerationRun:
    return FakeGenerationRun(
    id=uuid4(),
    attempt_count=attempt_count,
    worker_id=worker_id,
    operation_type="revision_sheet",
    request_payload={"scope": "chapter"},
    )


def test_runner_claims_and_processes_generation_run() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()
        run = make_run()

        claimed_runs = []
        handled_runs = []
        completed_runs = []
        recovered_runs = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            claimed_runs.append((worker_id, lease_duration_seconds))
            stop_event.set()
            return run

        def recover_runs():
            recovered_runs.append(True)
            return 0

        def heartbeat_run(**kwargs):
            return None

        def complete_run(**kwargs):
            completed_runs.append(kwargs)

        def fail_run(**kwargs):
            pytest.fail("The run should not fail.")

        async def handle_run(generation_run):
            handled_runs.append(generation_run)
            return FakeGenerationResult()

        async def fake_sleep(seconds: float) -> None:
            await asyncio.sleep(0)

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=recover_runs,
            heartbeat_run=heartbeat_run,
            complete_run=complete_run,
            fail_run=fail_run,
            handle_run=handle_run,
            sleep=fake_sleep,
        )

        assert claimed_runs
        assert claimed_runs[0] == (
            settings.worker_id,
            settings.lease_duration_seconds,
        )
        assert handled_runs == [run]
        assert len(completed_runs) == 1
        assert recovered_runs

    asyncio.run(scenario())


def test_runner_waits_when_queue_is_empty() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()

        claim_count = 0
        sleep_calls = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            nonlocal claim_count
            claim_count += 1

        def recover_runs():
            return 0

        async def fake_sleep(seconds: float) -> None:
            sleep_calls.append(seconds)
            stop_event.set()

        async def handle_run(generation_run):
            pytest.fail("No generation run should be handled.")

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=recover_runs,
            heartbeat_run=lambda **kwargs: None,
            complete_run=lambda **kwargs: None,
            fail_run=lambda **kwargs: None,
            handle_run=handle_run,
            sleep=fake_sleep,
        )

        assert claim_count == 1
        assert sleep_calls == [settings.poll_interval_seconds]

    asyncio.run(scenario())


def test_runner_renews_heartbeat_during_long_processing() -> None:
    async def scenario() -> None:
        settings = WorkerSettings.from_env(
            {
                "WORKER_POLL_INTERVAL_SECONDS": "5",
                "WORKER_LEASE_DURATION_SECONDS": "30",
                "WORKER_HEARTBEAT_INTERVAL_SECONDS": "1",
                "WORKER_RECOVERY_INTERVAL_SECONDS": "30",
            }
        )

        stop_event = asyncio.Event()
        handler_started = asyncio.Event()
        heartbeat_called = asyncio.Event()

        run = make_run()
        heartbeat_calls = []
        completed_runs = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            return run

        def recover_runs():
            return 0

        def heartbeat_run(**kwargs):
            heartbeat_calls.append(kwargs)
            heartbeat_called.set()

        def complete_run(**kwargs):
            completed_runs.append(kwargs)

        async def handle_run(generation_run):
            handler_started.set()
            await heartbeat_called.wait()
            return FakeGenerationResult()

        async def fake_sleep(seconds: float) -> None:
            await asyncio.sleep(0)

        async def stop_after_processing() -> None:
            await handler_started.wait()
            await heartbeat_called.wait()
            stop_event.set()

        stopper = asyncio.create_task(stop_after_processing())

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=recover_runs,
            heartbeat_run=heartbeat_run,
            complete_run=complete_run,
            fail_run=lambda **kwargs: None,
            handle_run=handle_run,
            sleep=fake_sleep,
        )

        await stopper

        assert heartbeat_calls
        assert heartbeat_calls[0]["run_id"] == run.id
        assert heartbeat_calls[0]["worker_id"] == run.worker_id
        assert heartbeat_calls[0]["attempt_count"] == run.attempt_count
        assert completed_runs

    asyncio.run(scenario())


def test_runner_completes_run_with_generation_metrics() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()
        run = make_run()

        completed_runs = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            return run

        def recover_runs():
            return 0

        def complete_run(**kwargs):
            completed_runs.append(kwargs)
            stop_event.set()

        async def handle_run(generation_run):
            return FakeGenerationResult(
                input_tokens=1500,
                output_tokens=800,
                estimated_cost_eur=0.002,
            )

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=recover_runs,
            heartbeat_run=lambda **kwargs: None,
            complete_run=complete_run,
            fail_run=lambda **kwargs: None,
            handle_run=handle_run,
            sleep=lambda seconds: asyncio.sleep(0),
        )

        assert len(completed_runs) == 1

        completion = completed_runs[0]

        assert completion["run_id"] == run.id
        assert completion["worker_id"] == run.worker_id
        assert completion["attempt_count"] == run.attempt_count
        assert completion["input_tokens"] == 1500
        assert completion["output_tokens"] == 800
        assert completion["estimated_cost_eur"] == 0.002

    asyncio.run(scenario())


def test_runner_stops_claiming_after_stop_event() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()

        claim_count = 0
        handled_runs = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            nonlocal claim_count
            claim_count += 1

        def recover_runs():
            return 0

        async def fake_sleep(seconds: float) -> None:
            stop_event.set()

        async def handle_run(generation_run):
            handled_runs.append(generation_run)

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=recover_runs,
            heartbeat_run=lambda **kwargs: None,
            complete_run=lambda **kwargs: None,
            fail_run=lambda **kwargs: None,
            handle_run=handle_run,
            sleep=fake_sleep,
        )

        assert claim_count == 1
        assert handled_runs == []

    asyncio.run(scenario())


def test_runner_routes_retryable_error_to_failure_handler() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()
        run = make_run()

        failure_calls = []

        class FakeProcessingError(Exception):
            error_code = "provider_timeout"
            retryable = True

        def claim_run(worker_id: str, lease_duration_seconds: int):
            return run

        def fail_run(**kwargs):
            failure_calls.append(kwargs)
            stop_event.set()

        async def handle_run(generation_run):
            raise FakeProcessingError()

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=lambda: 0,
            heartbeat_run=lambda **kwargs: None,
            complete_run=lambda **kwargs: None,
            fail_run=fail_run,
            handle_run=handle_run,
            sleep=lambda seconds: asyncio.sleep(0),
        )

        assert len(failure_calls) == 1

        failure = failure_calls[0]

        assert failure["run_id"] == run.id
        assert failure["worker_id"] == run.worker_id
        assert failure["attempt_count"] == run.attempt_count
        assert failure["error_code"] == "provider_timeout"
        assert failure["retryable"] is True

    asyncio.run(scenario())


def test_runner_does_not_finalize_run_if_handler_is_cancelled() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()
        run = make_run()

        completed_runs = []
        failed_runs = []

        async def handle_run(generation_run):
            raise asyncio.CancelledError

        def claim_run(worker_id: str, lease_duration_seconds: int):
            return run

        async def fake_sleep(seconds: float) -> None:
            stop_event.set()

        with pytest.raises(asyncio.CancelledError):
            await run_worker(
                settings=settings,
                stop_event=stop_event,
                claim_run=claim_run,
                recover_runs=lambda: 0,
                heartbeat_run=lambda **kwargs: None,
                complete_run=lambda **kwargs: completed_runs.append(kwargs),
                fail_run=lambda **kwargs: failed_runs.append(kwargs),
                handle_run=handle_run,
                sleep=fake_sleep,
            )

        assert completed_runs == []
        assert failed_runs == []

    asyncio.run(scenario())


def test_runner_routes_non_retryable_error_to_failure_handler() -> None:
    async def scenario() -> None:
        settings = make_settings()
        stop_event = asyncio.Event()
        run = make_run()

        failure_calls = []

        class FakeProcessingError(Exception):
            error_code = "GEMINI_API_ERROR"
            retryable = False

        def claim_run(worker_id: str, lease_duration_seconds: int):
            return run

        def fail_run(**kwargs):
            failure_calls.append(kwargs)
            stop_event.set()

        async def handle_run(generation_run):
            raise FakeProcessingError("Invalid API request")

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=lambda: 0,
            heartbeat_run=lambda **kwargs: None,
            complete_run=lambda **kwargs: None,
            fail_run=fail_run,
            handle_run=handle_run,
            sleep=lambda seconds: asyncio.sleep(0),
        )

        assert len(failure_calls) == 1

        failure = failure_calls[0]

        assert failure["run_id"] == run.id
        assert failure["error_code"] == "GEMINI_API_ERROR"
        assert failure["retryable"] is False

    asyncio.run(scenario())




def test_runner_does_not_finalize_run_after_ownership_loss() -> None:
    async def scenario() -> None:
        settings = WorkerSettings.from_env(
            {
                "WORKER_POLL_INTERVAL_SECONDS": "5",
                "WORKER_LEASE_DURATION_SECONDS": "30",
                "WORKER_HEARTBEAT_INTERVAL_SECONDS": "1",
                "WORKER_RECOVERY_INTERVAL_SECONDS": "30",
            }
        )

        stop_event = asyncio.Event()
        run = make_run()

        claim_count = 0
        completed_runs = []
        failed_runs = []

        def claim_run(worker_id: str, lease_duration_seconds: int):
            nonlocal claim_count
            claim_count += 1

            if claim_count == 1:
                return run

            stop_event.set()
            return None

        def heartbeat_run(**kwargs):
            raise GenerationRunOwnershipError(
                "Generation run ownership lost."
            )

        async def handle_run(generation_run):
            await asyncio.sleep(0.05)
            return FakeGenerationResult()

        await run_worker(
            settings=settings,
            stop_event=stop_event,
            claim_run=claim_run,
            recover_runs=lambda: 0,
            heartbeat_run=heartbeat_run,
            complete_run=lambda **kwargs: completed_runs.append(kwargs),
            fail_run=lambda **kwargs: failed_runs.append(kwargs),
            handle_run=handle_run,
            sleep=lambda seconds: asyncio.sleep(0),
        )

        assert claim_count == 2
        assert completed_runs == []
        assert failed_runs == []

    asyncio.run(scenario())