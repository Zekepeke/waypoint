from __future__ import annotations

from typing import AsyncIterator

from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.places.http import shared_http


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """A client per request over the shared connections. Tests override this with a fake."""
    async with OpenDataPlacesClient(http=shared_http(), owns_http=False) as client:
        yield client
