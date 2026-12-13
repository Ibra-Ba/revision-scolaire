
import pytest

from worker.config import WorkerSettings


def test_worker_settings_default_values() -> None:
    settings = WorkerSettings.from_env({})

    assert settings.poll_interval_seconds == 5
    assert settings.lease_duration_seconds == 300
    assert settings.heartbeat_interval_seconds == 60
    assert settings.recovery_interval_seconds == 30


def test_worker_settings_generates_worker_id() -> None:
    settings = WorkerSettings.from_env({})

    assert settings.worker_id
    assert len(settings.worker_id.split("-")) >= 3


def test_worker_settings_generates_unique_worker_ids() -> None:
    first = WorkerSettings.from_env({})
    second = WorkerSettings.from_env({})

    assert first.worker_id != second.worker_id


def test_worker_settings_reads_environment_variables() -> None:
    environ = {
        "WORKER_POLL_INTERVAL_SECONDS": "10",
        "WORKER_LEASE_DURATION_SECONDS": "600",
        "WORKER_HEARTBEAT_INTERVAL_SECONDS": "120",
        "WORKER_RECOVERY_INTERVAL_SECONDS": "45",
    }

    settings = WorkerSettings.from_env(environ)

    assert settings.poll_interval_seconds == 10
    assert settings.lease_duration_seconds == 600
    assert settings.heartbeat_interval_seconds == 120
    assert settings.recovery_interval_seconds == 45


@pytest.mark.parametrize(
    "variable",
    [
        "WORKER_POLL_INTERVAL_SECONDS",
        "WORKER_LEASE_DURATION_SECONDS",
        "WORKER_HEARTBEAT_INTERVAL_SECONDS",
        "WORKER_RECOVERY_INTERVAL_SECONDS",
    ],
)
def test_worker_settings_rejects_non_integer_values(
    variable: str,
) -> None:
    with pytest.raises(ValueError, match="valid integer"):
        WorkerSettings.from_env({variable: "invalid"})


@pytest.mark.parametrize(
    "variable",
    [
        "WORKER_POLL_INTERVAL_SECONDS",
        "WORKER_LEASE_DURATION_SECONDS",
        "WORKER_HEARTBEAT_INTERVAL_SECONDS",
        "WORKER_RECOVERY_INTERVAL_SECONDS",
    ],
)
@pytest.mark.parametrize("value", ["0", "-1"])
def test_worker_settings_rejects_non_positive_values(
    variable: str,
    value: str,
) -> None:
    with pytest.raises(ValueError, match="strictly positive"):
        WorkerSettings.from_env({variable: value})


def test_worker_settings_rejects_heartbeat_equal_to_lease() -> None:
    environ = {
        "WORKER_LEASE_DURATION_SECONDS": "60",
        "WORKER_HEARTBEAT_INTERVAL_SECONDS": "60",
    }

    with pytest.raises(ValueError, match="strictly lower"):
        WorkerSettings.from_env(environ)


def test_worker_settings_rejects_heartbeat_greater_than_lease() -> None:
    environ = {
        "WORKER_LEASE_DURATION_SECONDS": "60",
        "WORKER_HEARTBEAT_INTERVAL_SECONDS": "90",
    }

    with pytest.raises(ValueError, match="strictly lower"):
        WorkerSettings.from_env(environ)


def test_worker_settings_is_immutable() -> None:
    settings = WorkerSettings.from_env({})

    with pytest.raises(AttributeError):
        settings.poll_interval_seconds = 10  # type: ignore[misc]
