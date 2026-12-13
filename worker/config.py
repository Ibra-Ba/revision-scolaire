
"""Configuration for the standalone generation worker."""

import os
import socket
from dataclasses import dataclass
from uuid import uuid4


def _positive_int(
    environ: dict[str, str],
    name: str,
    default: int,
) -> int:
    """Read and validate a strictly positive integer environment variable."""

    raw_value = environ.get(name, str(default))

    try:
        value = int(raw_value)
    except ValueError as exc:
        raise ValueError(
            f"{name} must be a valid integer."
        ) from exc

    if value <= 0:
        raise ValueError(f"{name} must be strictly positive.")

    return value


def _generate_worker_id() -> str:
    """Generate a unique identifier for this worker process."""

    hostname = socket.gethostname()
    process_id = os.getpid()
    unique_id = uuid4().hex[:12]

    return f"{hostname}-{process_id}-{unique_id}"


@dataclass(frozen=True, slots=True)
class WorkerSettings:
    """Runtime settings for the generation worker."""

    poll_interval_seconds: int
    lease_duration_seconds: int
    heartbeat_interval_seconds: int
    recovery_interval_seconds: int
    worker_id: str

    @classmethod
    def from_env(
        cls,
        environ: dict[str, str] | None = None,
    ) -> "WorkerSettings":
        """Build worker settings from environment variables."""

        env = environ if environ is not None else os.environ

        poll_interval = _positive_int(
            env,
            "WORKER_POLL_INTERVAL_SECONDS",
            5,
        )

        lease_duration = _positive_int(
            env,
            "WORKER_LEASE_DURATION_SECONDS",
            300,
        )

        heartbeat_interval = _positive_int(
            env,
            "WORKER_HEARTBEAT_INTERVAL_SECONDS",
            60,
        )

        recovery_interval = _positive_int(
            env,
            "WORKER_RECOVERY_INTERVAL_SECONDS",
            30,
        )

        if heartbeat_interval >= lease_duration:
            raise ValueError(
                "WORKER_HEARTBEAT_INTERVAL_SECONDS must be "
                "strictly lower than WORKER_LEASE_DURATION_SECONDS."
            )

        return cls(
            poll_interval_seconds=poll_interval,
            lease_duration_seconds=lease_duration,
            heartbeat_interval_seconds=heartbeat_interval,
            recovery_interval_seconds=recovery_interval,
            worker_id=_generate_worker_id(),
        )


worker_settings = WorkerSettings.from_env()
