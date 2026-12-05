from __future__ import annotations

from typing import Any, AsyncIterator, Optional

from recommendation_system.config import get_recommender_settings
from recommendation_system.places import OpenDataPlacesClient, PlacesClient
from recommendation_system.places.destinations import (
    COLLECTION,
    DOCUMENT,
    PART_DOCUMENT,
    DestinationStore,
    join_stored,
)
from recommendation_system.places.geoapify_usage import firestore_store, usage as geoapify_usage
from recommendation_system.places.http import shared_http
from recommendation_system.places.photos import PlacePhotoFinder
from recommendation_system.places.stored_searches import StoredSearches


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
    """The stored destination list, from its index document and its parts: a few Firestore reads."""
    from app.firebase import get_db

    collection = get_db().collection(COLLECTION)

    def read(name: str) -> Optional[dict[str, Any]]:
        snap = collection.document(name).get()
        return snap.to_dict() if snap.exists else None

    return join_stored(read(DOCUMENT), lambda i: read(PART_DOCUMENT.format(i)))


def get_destination_store() -> DestinationStore:
    """One store for the process, so the Firestore document is read about once a day however many trips ask."""
    global _destination_store
    if _destination_store is None:
        _destination_store = DestinationStore(read_stored=_read_stored_destinations)
    return _destination_store


_stored_searches: Optional[StoredSearches] = None


def get_stored_searches() -> StoredSearches:
    """The place searches kept in Firestore (places/stored_searches.py), and the day's Geoapify credits counted there
    too (places/geoapify_usage.py): both shared by every request in the process."""
    global _stored_searches
    from app.firebase import get_db

    if not geoapify_usage.attached:
        geoapify_usage.attach(*firestore_store(get_db))
    if _stored_searches is None:
        _stored_searches = StoredSearches(get_db)
    return _stored_searches


async def get_places_client() -> AsyncIterator[PlacesClient]:
    """A client per request over the shared connections, with the stored searches under its memory cache and the
    day's Geoapify budget. Tests override this with a fake."""
    from app.config import get_settings

    async with OpenDataPlacesClient(http=shared_http(), owns_http=False, destinations=get_destination_store(),
                                    stored=get_stored_searches(),
                                    daily_budget=get_settings().geoapify_daily_budget) as client:
        yield client
