from __future__ import annotations

from typing import Any, AsyncIterator, Optional

from recommendation_system.config import get_recommender_settings
from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.places.destinations import COLLECTION, DOCUMENT, DestinationStore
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


_destination_store: Optional[DestinationStore] = None


def _read_stored_destinations() -> Optional[dict[str, Any]]:
    """The one document the stored destination list is kept in: a single Firestore read."""
    from app.firebase import get_db

    snap = get_db().collection(COLLECTION).document(DOCUMENT).get()
    return snap.to_dict() if snap.exists else None


def get_destination_store() -> DestinationStore:
    """One store for the process, so the Firestore document is read about once a day however many trips ask."""
    global _destination_store
    if _destination_store is None:
        _destination_store = DestinationStore(read_stored=_read_stored_destinations)
    return _destination_store


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """A client per request over the shared connections. Tests override this with a fake."""
    async with OpenDataPlacesClient(http=shared_http(), owns_http=False,
                                    destinations=get_destination_store()) as client:
        yield client
