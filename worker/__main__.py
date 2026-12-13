
"""Command-line entry point for the generation worker."""

import asyncio

from worker.lifecycle import run_worker_lifecycle


def main() -> None:
    """Start the worker process."""

    try:
        from worker.bootstrap import build_worker
    except ImportError as exc:
        raise RuntimeError(
            "Worker bootstrap is not available yet. "
            "Implement worker/bootstrap.py before starting the process."
        ) from exc

    worker, shutdown = build_worker()

    asyncio.run(
        run_worker_lifecycle(
            worker,
            shutdown=shutdown,
        )
    )


if __name__ == "__main__":
    main()
