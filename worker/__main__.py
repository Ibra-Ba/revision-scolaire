
"""Command-line entry point for the generation worker."""

import asyncio

from api.services.generation.gemini_client import GeminiClient
from worker.handlers.generation import build_generation_handler
from worker.lifecycle import run_worker_lifecycle


async def run() -> None:
    """Initialize dependencies and run the generation worker."""

    client = GeminiClient()

    try:
        from worker.bootstrap import build_worker

        handler = build_generation_handler(client)
        worker, worker_shutdown = build_worker(handle_run=handler)

    except BaseException:
        await client.aclose()
        raise

    async def shutdown() -> None:
        """Close Gemini and database resources."""
        try:
            await client.aclose()
        finally:
            await worker_shutdown()

    await run_worker_lifecycle(
        worker,
        shutdown=shutdown,
    )


def main() -> None:
    """Start the worker process."""
    asyncio.run(run())


if __name__ == "__main__":
    main()
