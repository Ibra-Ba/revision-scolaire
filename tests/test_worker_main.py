
"""Tests for the worker command-line entry point."""

import asyncio
from unittest.mock import AsyncMock, Mock

from worker import __main__ as worker_main


def test_run_closes_gemini_client_and_worker_resources(
    monkeypatch,
) -> None:
    fake_client = Mock()
    fake_client.aclose = AsyncMock()

    fake_handler = Mock()
    fake_shutdown = AsyncMock()

    async def fake_worker_callable(stop_event: object) -> None:
        return None

    fake_lifecycle = AsyncMock()

    async def lifecycle_side_effect(
        worker: object,
        *,
        shutdown,
    ) -> None:
        await shutdown()

    fake_lifecycle.side_effect = lifecycle_side_effect

    monkeypatch.setattr(
        worker_main,
        "GeminiClient",
        Mock(return_value=fake_client),
    )
    monkeypatch.setattr(
        worker_main,
        "build_generation_handler",
        Mock(return_value=fake_handler),
    )
    monkeypatch.setattr(
        "worker.bootstrap.build_worker",
        Mock(return_value=(fake_worker_callable, fake_shutdown)),
    )
    monkeypatch.setattr(
        worker_main,
        "run_worker_lifecycle",
        fake_lifecycle,
    )

    asyncio.run(worker_main.run())

    fake_client.aclose.assert_awaited_once()
    fake_shutdown.assert_awaited_once()
    fake_lifecycle.assert_awaited_once()


def test_run_closes_gemini_client_when_worker_initialization_fails(
    monkeypatch,
) -> None:
    fake_client = Mock()
    fake_client.aclose = AsyncMock()

    monkeypatch.setattr(
        worker_main,
        "GeminiClient",
        Mock(return_value=fake_client),
    )
    monkeypatch.setattr(
        worker_main,
        "build_generation_handler",
        Mock(return_value=Mock()),
    )
    monkeypatch.setattr(
        "worker.bootstrap.build_worker",
        Mock(side_effect=RuntimeError("Worker initialization failed")),
    )

    try:
        asyncio.run(worker_main.run())
    except RuntimeError as exc:
        assert str(exc) == "Worker initialization failed"
    else:
        raise AssertionError("Expected worker initialization to fail")

    fake_client.aclose.assert_awaited_once()