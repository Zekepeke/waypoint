"""Places a nearby answer listed that the trip's data doesn't have (TomTom's restaurants, cafes and bars), kept so the
link to one opens its card and map pin like any of the trip's places.

Stored at trips/{tripId}/assistantPlaces/{placeId} as a Recommendation (status "below_threshold": found, not
offered), apart from the trip's scored places, so the planner never sees them. Written when places_near lists them,
read by the card endpoint (api/router.py) when a place id isn't among the trip's own. Deleting the trip deletes them
(recursive_delete).
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Place
from recommendation_system.places.opening_hours import format_opening_hours
from recommendation_system.schemas import Recommendation
from trip_assistant.changes.booking import booked_recommendation
from trip_assistant.context.nearby import NearbyPlace

COLLECTION = "assistantPlaces"
FOUND_REASON = "Found nearby by the trip assistant"


def live_recommendation(place: NearbyPlace, config: RecommenderConfig) -> Recommendation:
    found = Place(id=place.place_id, name=place.name, location=place.location, types=(place.category,),
                  primary_type=place.category, opening_periods=place.periods, address=place.address,
                  # The card shows hours in OSM's format, as for the trip's places whose hours came from TomTom.
                  opening_hours=format_opening_hours(place.periods) if place.periods is not None else None,
                  hours_source="tomtom" if place.periods is not None else None)
    return booked_recommendation(found, config).model_copy(
        update={"category": place.category, "reasons": [FOUND_REASON]})


def save_live_places(db: FirestoreClient, trip_id: str, places: Sequence[NearbyPlace],
                     config: RecommenderConfig) -> None:
    """One batched write; a place listed again is overwritten with what was found this time."""
    if not places:
        return
    batch = db.batch()
    collection = db.collection("trips").document(trip_id).collection(COLLECTION)
    for place in places:
        batch.set(collection.document(place.place_id),
                  live_recommendation(place, config).model_dump(by_alias=True, mode="json"))
    batch.commit()


def load_live_place(db: FirestoreClient, trip_id: str, place_id: str) -> Optional[Recommendation]:
    snap = db.collection("trips").document(trip_id).collection(COLLECTION).document(place_id).get()
    return Recommendation.model_validate(snap.to_dict()) if snap.exists else None
