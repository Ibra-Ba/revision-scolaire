
"""Process lifecycle and graceful shutdown for the generation worker."""

import asyncio
import signal
from collections.abc import Awaitable, Callable

WorkerCallable = Callable[[asyncio.Event], Awaitable[None]]
ShutdownCallable = Callable[[], Awaitable[None]]


def install_signal_handlers(
    stop_event: asyncio.Event,
    *,
    loop: asyncio.AbstractEventLoop | None = None,
) -> Callable[[], None]:
    """Install SIGINT/SIGTERM handlers and return a restoration callback."""

    event_loop = loop or asyncio.get_running_loop()
    installed_signals: list[signal.Signals] = []

    for sig in (signal.SIGINT, signal.SIGTERM):
        event_loop.add_signal_handler(sig, stop_event.set)
        installed_signals.append(sig)

    def restore() -> None:
        for sig in installed_signals:
            event_loop.remove_signal_handler(sig)

    return restore


async def run_worker_lifecycle(
    worker: WorkerCallable,
    *,
    shutdown: ShutdownCallable | None = None,
) -> None:
    """Run the worker until it stops, then restore signals and close resources."""

    stop_event = asyncio.Event()
    restore_handlers = install_signal_handlers(stop_event)

    try:
        await worker(stop_event)
    finally:
        restore_handlers()

        if shutdown is not None:
            await shutdown()
