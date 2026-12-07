from __future__ import annotations

from functools import lru_cache
import logging
from typing import Any, Optional

import httpx

from app.config import get_settings

logger = logging.getLogger(__name__)

DEFAULT_DUFFEL_BASE_URL = "https://api.duffel.com"
DEFAULT_DUFFEL_VERSION = "v2"


class DuffelError(Exception):
    """Base exception for all Duffel API errors."""

    def __init__(self, message: str, status_code: Optional[int] = None, errors: Optional[list[dict[str, Any]]] = None) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.errors = errors or []


class DuffelAuthenticationError(DuffelError):
    """Raised when the Duffel API token is invalid, expired, or missing."""


class DuffelRateLimitError(DuffelError):
    """Raised when Duffel rate limits are exceeded (HTTP 429)."""


class DuffelAPIError(DuffelError):
    """Raised when Duffel returns an API error response (e.g. 400 Bad Request, 404, 500)."""


class DuffelClient:
    """Async client for interacting with the Duffel Flights & Stays API."""

    def __init__(
        self,
        api_token: Optional[str] = None,
        base_url: str = DEFAULT_DUFFEL_BASE_URL,
        version: str = DEFAULT_DUFFEL_VERSION,
        timeout_seconds: float = 20.0,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        token = api_token if api_token is not None else get_settings().duffel_api_token
        self.api_token = (token or "").strip()
        self.base_url = base_url.rstrip("/")
        self.version = version
        self.timeout_seconds = timeout_seconds
        self._http_client = http_client
        self._owns_http_client = http_client is None

    @property
    def is_configured(self) -> bool:
        """True if an API token has been supplied."""
        return bool(self.api_token)

    @property
    def is_test_mode(self) -> bool:
        """True if using a Duffel sandbox/test token (starts with 'duffel_test_')."""
        return self.api_token.startswith("duffel_test_")

    def _headers(self) -> dict[str, str]:
        if not self.is_configured:
            raise DuffelAuthenticationError("Duffel API token is not configured in environment (DUFFEL_API_TOKEN).")
        return {
            "Authorization": f"Bearer {self.api_token}",
            "Duffel-Version": self.version,
            "Accept": "application/json",
            "Content-Type": "application/json",
            "User-Agent": "Waypoint/0.1 (Purdue CS307 Trip Planner; +https://github.com/Zekepeke/waypoint)",
        }

    def _get_client(self) -> httpx.AsyncClient:
        if self._http_client is None or self._http_client.is_closed:
            self._http_client = httpx.AsyncClient(
                timeout=self.timeout_seconds,
                limits=httpx.Limits(max_connections=30, max_keepalive_connections=10),
            )
        return self._http_client

    async def aclose(self) -> None:
        """Close the underlying HTTP client if owned by this instance."""
        if self._owns_http_client and self._http_client is not None and not self._http_client.is_closed:
            await self._http_client.aclose()
            self._http_client = None

    async def __aenter__(self) -> "DuffelClient":
        return self

    async def __aexit__(self, exc_type: Any, exc_val: Any, exc_tb: Any) -> None:
        await self.aclose()

    async def request(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Execute an authenticated request against the Duffel API."""
        return (await self.request_with_status(method, path, json=json, params=params))[1]

    async def request_with_status(
        self,
        method: str,
        path: str,
        *,
        json: Optional[dict[str, Any]] = None,
        params: Optional[dict[str, Any]] = None,
    ) -> tuple[int, dict[str, Any]]:
        """Like request, with the response's HTTP status too (errors carry theirs in DuffelError.status_code)."""
        url = f"{self.base_url}/{path.lstrip('/')}"
        client = self._get_client()
        headers = self._headers()

        try:
            response = await client.request(
                method=method.upper(),
                url=url,
                headers=headers,
                json=json,
                params=params,
            )
        except httpx.TimeoutException as exc:
            logger.warning("Duffel API request timed out: %s %s", method, path)
            raise DuffelAPIError(f"Duffel request timed out: {exc}") from exc
        except httpx.RequestError as exc:
            logger.warning("Duffel API network error: %s %s: %r", method, path, exc)
            raise DuffelAPIError(f"Duffel network error: {exc}") from exc

        if response.status_code == 401:
            raise DuffelAuthenticationError("Duffel authentication failed: invalid or expired API token.", status_code=401)
        if response.status_code == 429:
            raise DuffelRateLimitError("Duffel rate limit exceeded. Please retry later.", status_code=429)

        try:
            data = response.json()
        except Exception:
            data = {}

        if not response.is_success:
            errors = data.get("errors") if isinstance(data, dict) else []
            first_msg = errors[0].get("message") if errors and isinstance(errors[0], dict) else None
            msg = first_msg or f"Duffel API error (HTTP {response.status_code})"
            raise DuffelAPIError(msg, status_code=response.status_code, errors=errors)

        return response.status_code, (data if isinstance(data, dict) else {"data": data})

    async def get(self, path: str, *, params: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Perform a GET request to Duffel."""
        return await self.request("GET", path, params=params)

    async def post(self, path: str, *, json: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """Perform a POST request to Duffel."""
        return await self.request("POST", path, json=json)

    async def ping(self) -> bool:
        """Validate whether the configured Duffel credentials are valid by querying places suggestions."""
        if not self.is_configured:
            return False
        try:
            res = await self.get("/air/airports", params={"limit": 1})
            return "data" in res
        except DuffelError:
            return False


@lru_cache
def get_duffel_client() -> DuffelClient:
    """Return a cached DuffelClient configured with the current environment settings."""
    return DuffelClient()

