"""One HTTP client for the process, so connections (and TLS handshakes) to Photon, Geoapify, Wikipedia and
Mapbox are reused across requests instead of paid on each one. Closed when the app shuts down."""

from __future__ import annotations

from typing import Optional

import httpx

from recommendation_system.config import get_recommender_config

_shared: Optional[httpx.AsyncClient] = None


def shared_http() -> httpx.AsyncClient:
    global _shared
    if _shared is None or _shared.is_closed:
        _shared = httpx.AsyncClient(timeout=get_recommender_config().search.timeout_s,
                                    limits=httpx.Limits(max_connections=50, max_keepalive_connections=20))
    return _shared


async def close_shared_http() -> None:
    global _shared
    if _shared is not None and not _shared.is_closed:
        await _shared.aclose()
    _shared = None
