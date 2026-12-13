
"""Tests for the worker process lifecycle."""

import asyncio
import signal
from collections.abc import Callable

import pytest

from worker.lifecycle import (
    install_signal_handlers,
    run_worker_lifecycle,
)


class FakeLoop:
    """Minimal event-loop substitute for signal-handler tests."""

    def __init__(self) -> None:
        self.handlers: dict[signal.Signals, Callable[[], None]] = {}
        self.removed: list[signal.Signals] = []

    def add_signal_handler(
        self,
        sig: signal.Signals,
        callback: Callable[[], None],
    ) -> None:
        self.handlers[sig] = callback

    def remove_signal_handler(self, sig: signal.Signals) -> bool:
        self.removed.append(sig)
        self.handlers.pop(sig, None)
        return True


def test_install_signal_handlers_registers_sigint_and_sigterm() -> None:
    stop_event = asyncio.Event()
    loop = FakeLoop()

    restore = install_signal_handlers(stop_event, loop=loop)  # type: ignore[arg-type]

    assert signal.SIGINT in loop.handlers
    assert signal.SIGTERM in loop.handlers

    restore()

    assert loop.removed == [signal.SIGINT, signal.SIGTERM]
    assert loop.handlers == {}


def test_signal_handler_sets_stop_event() -> None:
    stop_event = asyncio.Event()
    loop = FakeLoop()

    install_signal_handlers(stop_event, loop=loop)  # type: ignore[arg-type]

    loop.handlers[signal.SIGTERM]()

    assert stop_event.is_set()



def test_lifecycle_runs_worker_and_shutdown(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    stop_event_received = False
    shutdown_called = False
    restore_called = False

    def fake_install(
        stop_event: asyncio.Event,
    ) -> Callable[[], None]:
        nonlocal restore_called

        def restore() -> None:
            nonlocal restore_called
            restore_called = True

        return restore

    async def worker(stop_event: asyncio.Event) -> None:
        nonlocal stop_event_received
        stop_event_received = True
        stop_event.set()

    async def shutdown() -> None:
        nonlocal shutdown_called
        shutdown_called = True

    monkeypatch.setattr(
        "worker.lifecycle.install_signal_handlers",
        fake_install,
    )

    asyncio.run(run_worker_lifecycle(worker, shutdown=shutdown))    

    assert stop_event_received
    assert shutdown_called
    assert restore_called



def test_lifecycle_restores_handlers_when_worker_fails(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restore_called = False
    shutdown_called = False

    def fake_install(
        stop_event: asyncio.Event,
    ) -> Callable[[], None]:
        def restore() -> None:
            nonlocal restore_called
            restore_called = True

        return restore

    async def worker(stop_event: asyncio.Event) -> None:
        raise RuntimeError("worker failure")

    async def shutdown() -> None:
        nonlocal shutdown_called
        shutdown_called = True

    monkeypatch.setattr(
        "worker.lifecycle.install_signal_handlers",
        fake_install,
    )

    with pytest.raises(RuntimeError, match="worker failure"):
        asyncio.run(run_worker_lifecycle(worker, shutdown=shutdown))    

    assert restore_called
    assert shutdown_called



def test_lifecycle_works_without_shutdown_callback(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    restore_called = False

    def fake_install(
        stop_event: asyncio.Event,
    ) -> Callable[[], None]:
        def restore() -> None:
            nonlocal restore_called
            restore_called = True

        return restore

    async def worker(stop_event: asyncio.Event) -> None:
        stop_event.set()

    monkeypatch.setattr(
        "worker.lifecycle.install_signal_handlers",
        fake_install,
    )

    asyncio.run(run_worker_lifecycle(worker))   

    assert restore_called
