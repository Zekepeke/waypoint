from __future__ import annotations

from typing import AsyncIterator

from recommendation_system.places import GooglePlacesClient, PlacesClient


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """One HTTP client per request. Tests override this with a fake."""
    async with GooglePlacesClient() as client:
        yield client
