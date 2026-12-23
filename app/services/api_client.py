"""Centralized synchronous HTTP client for the Révi’Pote API."""

import httpx

from app.config import settings


class APIClient:
    def __init__(
        self,
        *,
        base_url: str = settings.api_base_url,
        timeout: float = 10.0,
    ) -> None:
        self._client = httpx.Client(
            base_url=base_url.rstrip("/"),
            timeout=timeout,
        )

    def get(self, path: str) -> httpx.Response:
        response = self._client.get(path)
        response.raise_for_status()
        return response

    def health_check(self) -> bool:
        try:
            response = self.get("/health")
            return response.json().get("status") == "ok"
        except (httpx.HTTPError, ValueError):
            return False

    def close(self) -> None:
        self._client.close()