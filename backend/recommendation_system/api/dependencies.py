from __future__ import annotations

from typing import AsyncIterator, Optional

import httpx

from recommendation_system.config import get_recommender_config
from recommendation_system.places import OpenDataPlacesClient, PlacesClient

_shared_http: Optional[httpx.AsyncClient] = None


def _http() -> httpx.AsyncClient:
    """One HTTP client for the process, so connections (and TLS handshakes) to Photon, Geoapify, Wikipedia
    and Mapbox are reused across requests instead of paid on each one."""
    global _shared_http
    if _shared_http is None or _shared_http.is_closed:
        _shared_http = httpx.AsyncClient(timeout=get_recommender_config().search.timeout_s,
                                         limits=httpx.Limits(max_connections=50, max_keepalive_connections=20))
    return _shared_http


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """A client per request over the shared connections. Tests override this with a fake."""
    async with OpenDataPlacesClient(http=_http(), owns_http=False) as client:
        yield client
