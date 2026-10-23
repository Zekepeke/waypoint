from __future__ import annotations

from typing import AsyncIterator

from recommendation_system.config import get_recommender_settings
from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.places.http import shared_http
from recommendation_system.places.photos import PlacePhotoFinder


def get_photo_finder() -> PlacePhotoFinder:
    """Place photos over the shared connections. Tests override this with a fake."""
    settings = get_recommender_settings()
    return PlacePhotoFinder(
        shared_http(),
        settings.wikimedia_user_agent,
        settings.mapillary_access_token,
        settings.pexels_api_key,
        settings.unsplash_access_key,
    )


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """A client per request over the shared connections. Tests override this with a fake."""
    async with OpenDataPlacesClient(http=shared_http(), owns_http=False) as client:
        yield client
