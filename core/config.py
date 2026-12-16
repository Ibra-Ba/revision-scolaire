"""Application configuration loaded from environment variables."""

import os
from collections.abc import Mapping


class Settings:
    def __init__(
        self,
        *,
        database_url: str,
        gemini_api_key: str | None = None,
        gemini_model: str = "gemini-3.1-flash-lite",
    ) -> None:
        if not database_url.strip():
            raise ValueError("DATABASE_URL cannot be blank.")

        if not gemini_model.strip():
            raise ValueError("GEMINI_MODEL cannot be blank.")

        self.database_url = database_url
        self.gemini_api_key = (
            gemini_api_key.strip() or None
            if gemini_api_key is not None
            else None
        )
        self.gemini_model = gemini_model

    @classmethod
    def from_env(
        cls,
        environ: Mapping[str, str] | None = None,
    ) -> "Settings":
        env = os.environ if environ is None else environ

        database_url = env.get("DATABASE_URL")
        if not database_url:
            raise RuntimeError("DATABASE_URL must be defined.")

        return cls(
            database_url=database_url,
            gemini_api_key=env.get("GEMINI_API_KEY"),
            gemini_model=env.get(
                "GEMINI_MODEL",
                "gemini-3.1-flash-lite",
            ),
        )


settings = Settings.from_env()