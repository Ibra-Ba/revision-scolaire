"""Frontend configuration loaded from environment variables."""

import os
from collections.abc import Mapping


class Settings:
    def __init__(self, *, api_base_url: str) -> None:
        normalized_url = api_base_url.strip().rstrip("/")

        if not normalized_url:
            raise ValueError("API_BASE_URL cannot be blank.")

        self.api_base_url = normalized_url

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ

        return cls(
            api_base_url=env.get(
                "API_BASE_URL",
                "http://localhost:8000",
            ),
        )


settings = Settings.from_env()
