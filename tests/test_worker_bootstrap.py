
"""Tests for worker dependency wiring."""

import asyncio
from unittest.mock import Mock

import pytest

from worker.bootstrap import (
    _execute_transaction,
    build_worker,
)


def test_execute_transaction_commits_on_success(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Mock()

    class FakeSessionContext:
        def __enter__(self) -> Mock:
            return db

        def __exit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr(
        "worker.bootstrap.SessionLocal",
        FakeSessionContext,
    )

    operation = Mock(return_value="result")

    result = _execute_transaction(operation, 123)

    operation.assert_called_once_with(db, 123)
    db.commit.assert_called_once()
    db.rollback.assert_not_called()
    assert result == "result"


def test_execute_transaction_rolls_back_on_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    db = Mock()

    class FakeSessionContext:
        def __enter__(self) -> Mock:
            return db

        def __exit__(self, *args: object) -> None:
            pass

    monkeypatch.setattr(
        "worker.bootstrap.SessionLocal",
        FakeSessionContext,
    )

    operation = Mock(side_effect=RuntimeError("database failure"))

    with pytest.raises(RuntimeError, match="database failure"):
        _execute_transaction(operation)

    db.rollback.assert_called_once()
    db.commit.assert_not_called()


def test_build_worker_requires_generation_handler() -> None:
    with pytest.raises(RuntimeError, match="No generation handler"):
        build_worker()


def test_build_worker_returns_worker_and_shutdown() -> None:
    async def fake_handler(run: object) -> object:
        return object()

    worker, shutdown = build_worker(fake_handler)

    assert callable(worker)
    assert callable(shutdown)
    assert asyncio.iscoroutinefunction(worker)
    assert asyncio.iscoroutinefunction(shutdown)


def test_worker_passes_injected_handler_to_runner(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_run_worker = Mock()

    async def async_fake_run_worker(**kwargs: object) -> None:
        fake_run_worker(**kwargs)

    monkeypatch.setattr(
        "worker.bootstrap.run_worker",
        async_fake_run_worker,
    )

    async def fake_handler(run: object) -> object:
        return object()

    worker, _ = build_worker(fake_handler)

    stop_event = asyncio.Event()
    asyncio.run(worker(stop_event))

    fake_run_worker.assert_called_once()

    call_kwargs = fake_run_worker.call_args.kwargs

    assert call_kwargs["handle_run"] is fake_handler
    assert call_kwargs["stop_event"] is stop_event


def test_worker_shutdown_disposes_database_engine(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake_engine = Mock()

    monkeypatch.setattr(
        "worker.bootstrap.engine",
        fake_engine,
    )

    async def fake_handler(run: object) -> object:
        return object()

    _, shutdown = build_worker(fake_handler)

    asyncio.run(shutdown())

    fake_engine.dispose.assert_called_once()