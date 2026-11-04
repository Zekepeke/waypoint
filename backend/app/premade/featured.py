"""The landing page's premade trip cards: one stored document, read at most once an hour per process."""

from __future__ import annotations

import logging

from google.cloud.firestore import Client as FirestoreClient

from app.premade.constants import FEATURED, FEATURED_DOC
from app.schemas.trips import FeaturedTripOut
from recommendation_system.places.cache import TTLCache

logger = logging.getLogger(__name__)

# The seed script is the only writer, so an hour's lag after a re-seed is fine. A miss (nothing seeded yet, or a
# failed read) is remembered only briefly, so the cards appear soon after seeding but a down database isn't hammered.
FOUND_TTL_S = 3600.0
MISSING_TTL_S = 60.0
_found: TTLCache[list[FeaturedTripOut]] = TTLCache(FOUND_TTL_S, max_items=1)
_missing: TTLCache[list[FeaturedTripOut]] = TTLCache(MISSING_TTL_S, max_items=1)
_KEY = "premade"


def forget() -> None:
    _found.clear()
    _missing.clear()


def list_featured(db: FirestoreClient) -> list[FeaturedTripOut]:
    """The premade trips, in the order they were seeded: one Firestore read on a cache miss, none otherwise."""
    cached = _found.get(_KEY)
    if cached is not None:
        return cached
    if (_missing.get(_KEY)) is not None:
        return []
    snap = db.collection(FEATURED).document(FEATURED_DOC).get()
    trips: list[FeaturedTripOut] = []
    for raw in ((snap.to_dict() or {}).get("trips") or []) if snap.exists else []:
        try:
            trips.append(FeaturedTripOut.model_validate(raw))
        except ValueError as exc:  # one bad entry mustn't hide the others
            logger.warning("Skipped a malformed featured trip: %r", exc)
    (_found if trips else _missing).put(_KEY, trips)
    return trips
