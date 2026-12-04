"""What Browse Trips, the homepage and a trip's preview read, kept ready so they cost a read or two, not hundreds.

  browseIndex/chunk-{0..CHUNKS-1}    trips.{tripId}: a listed trip's card (BrowseTripOut, with its budget and daily
                                     cost for sorting and matching). Every listed trip, in CHUNKS documents.
  tripPreviews/{tripId}              a public trip's preview: the trip and plan as a visitor sees them, its route and
                                     ratings, and its members' ids (for "is this mine"). One read opens it.

Kept up to date in the background (services/background.py), never while someone waits: every versioned edit of a
trip (repositories/trip_versions.mutate_trip, which also covers a plan being saved or edited), its sharing settings,
photo and description, a rating, and its deletion each call trip_changed, which reads the trip once, puts its card
in or takes it out of the index, and builds its preview again (or removes it, for a trip no longer public). Changes
to one trip a few seconds apart are refreshed once (DEBOUNCE_S).

Reading: services/browse.py reads the whole index (CHUNKS documents) at most every LISTING_TTL_S, and every Browse
Trips section, sort, collection and suggestion is worked out from that in memory. Until the index has been built
(scripts/build_browse_index.py) it falls back to reading the listed trips themselves.

Backend only: Firestore rules give clients no access.
"""

from __future__ import annotations

import asyncio
import logging
import zlib
from datetime import datetime, timezone
from typing import Any, Optional

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.field_path import FieldPath

from app.repositories.trips import TRIPS
from app.schemas.trips import BrowseTripOut, TripMember, TripOut
from app.services import background

logger = logging.getLogger(__name__)

INDEX = "browseIndex"
CHUNKS = 4  # a card is under 1 KB: room for thousands of listed trips within Firestore's 1 MB a document
PREVIEWS = "tripPreviews"
PREVIEW_FORMAT = 1  # bumped when what a preview holds changes: older ones are built again when read
DEBOUNCE_S = 3.0
MAX_ROUTE_POINTS = 600  # a road trip's route line, thinned: plenty for the preview's map


# --- The index ---

def chunk_id(trip_id: str) -> str:
    return f"chunk-{zlib.crc32(trip_id.encode()) % CHUNKS}"


def _chunk(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(INDEX).document(chunk_id(trip_id))


def is_listed(trip: TripOut) -> bool:
    """Listed in Browse Trips: public and listed, unless it's published as a separate copy (that copy is listed in
    its place: services/trip_publishing.py)."""
    return bool(trip.is_public and trip.is_shared_on_homepage and not trip.published_as)


def trip_cost(budget: Optional[dict[str, Any]]) -> Optional[float]:
    """What a trip comes to for one traveler, from its plan's budget summary (as stored, camelCase): its visits, meals
    and getting around, plus estimates for what the plan leaves out (places to stay, travel there and back when
    travel isn't suggested). The total the preview page shows; None for a plan without costs."""
    if not isinstance(budget, dict):
        return None
    transport = budget.get("transport") or {}
    estimate = budget.get("transportEstimate") or {}
    travel = transport.get("usd") if transport.get("kind") not in (None, "none") else estimate.get("usd")
    lodging = 0.0 if budget.get("lodgingIncluded") else budget.get("lodgingEstimateUsd")
    parts = [budget.get("activitiesUsd"), budget.get("mealsUsd"), budget.get("localTransitUsd"), lodging, travel]
    total = sum(float(p) for p in parts if isinstance(p, (int, float)))
    return round(total) if total > 0 else None


def entry_for(trip: TripOut, cost_usd: Optional[float] = None) -> dict[str, Any]:
    """A listed trip's card as the index keeps it: what strangers see of it (with what it costs one traveler), and
    its budget and daily cost (used to sort and match, never sent)."""
    from app.services.trips import browse_out, listed_budget_band

    out = browse_out(trip)
    if cost_usd is not None:  # as the preview totals it; else the trip's own (stored with its plan)
        band = listed_budget_band(cost_usd, trip.preferences.budget, trip.start_date, trip.end_date)
        out = out.model_copy(update={"cost_usd": cost_usd, "budget_band": band})
    entry = out.model_dump(by_alias=True, mode="json")
    entry["dailyCostUsd"] = trip.daily_cost_usd
    entry["budget"] = trip.preferences.budget
    return entry


def card_of(trip: BrowseTripOut) -> dict[str, Any]:
    """A listed trip's card as stored elsewhere (a traveler's Suggested for You): what strangers see, and its daily
    cost for matching."""
    entry = trip.model_dump(by_alias=True, mode="json")
    entry["dailyCostUsd"] = trip.daily_cost_usd
    return entry


def read_entries(db: Optional[FirestoreClient]) -> Optional[list[dict[str, Any]]]:
    """Every listed trip's card, from the CHUNKS documents; None when the index hasn't been built yet."""
    if db is None:
        return None
    refs = [db.collection(INDEX).document(f"chunk-{n}") for n in range(CHUNKS)]
    snaps = [s for s in db.get_all(refs) if getattr(s, "exists", False)]
    if not snaps:
        return None
    entries: list[dict[str, Any]] = []
    for snap in snaps:
        trips = (snap.to_dict() or {}).get("trips") or {}
        entries += [e for e in trips.values() if isinstance(e, dict)]
    return entries


def put_entry(db: FirestoreClient, trip: TripOut, cost_usd: Optional[float] = None) -> None:
    _chunk(db, trip.id).set({"trips": {trip.id: entry_for(trip, cost_usd)}}, merge=True)


def read_entry(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    snap = _chunk(db, trip_id).get()
    entry = ((snap.to_dict() or {}).get("trips") or {}).get(trip_id) if snap.exists else None
    return entry if isinstance(entry, dict) else None


def drop_entry(db: FirestoreClient, trip_id: str) -> None:
    try:
        _chunk(db, trip_id).update({FieldPath("trips", trip_id).to_api_repr(): firestore.DELETE_FIELD})
    except Exception as exc:  # no such chunk yet: nothing to take out
        logger.debug("Nothing to drop for %s: %r", trip_id, exc)


# --- Previews ---

def _preview_ref(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(PREVIEWS).document(trip_id)


def _lean(trip: TripOut) -> TripOut:
    """The trip without what a preview never shows (flight and hotel searches, member records but the owner's name),
    which is also most of a trip document's size."""
    owner = next((m for m in trip.trip_members.values() if m.role == "owner"), None)
    members = ({"owner": TripMember(username=owner.username, role="owner", joined_at=owner.joined_at)}
               if owner else {})
    return trip.model_copy(update={"flight_route": None, "hotel_options": None, "stay_hotels": [],
                                   "side_trip_flights": None, "trip_members": members, "share_link": None})


def _thin(points: list[Any]) -> list[Any]:
    if len(points) <= MAX_ROUTE_POINTS:
        return points
    step = len(points) / MAX_ROUTE_POINTS
    kept = [points[int(i * step)] for i in range(MAX_ROUTE_POINTS - 1)]
    return [*kept, points[-1]]


async def _plan_and_route(db: FirestoreClient, trip: TripOut):  # type: ignore[no-untyped-def]
    from app.repositories import trips as trips_repo
    from app.schemas.places import TripRouteResult
    from recommendation_system.api import service as recommender_service

    plan = await recommender_service.get_plan_for_trip(db, trip.id)
    plan = plan.model_copy(update={"version": trip.version, "suggestions": []})  # suggestions aren't previewed
    route = None
    saved = await asyncio.to_thread(trips_repo.load_saved_route, db, trip.id) if trip.trip_type != "destination" else None
    if saved and isinstance(saved.get("route"), dict):
        try:
            # Kept without its trip's id (services/trips._keep_route): it's given back here, as GET /route does.
            route = TripRouteResult.model_validate({**saved["route"], "tripId": trip.id})
            route = route.model_copy(update={"points": _thin(list(route.points))})
        except Exception as exc:  # drawn without the route line, as when GET /route fails
            logger.warning("Trip %s's stored route can't be read for its preview: %r", trip.id, exc)
    return plan, route


def build_preview(db: FirestoreClient, trip: TripOut) -> dict[str, Any]:
    """The preview document for a trip: everything its preview page shows, as a visitor sees it."""
    from app.schemas.workspace import TripWorkspace
    from app.services import shared_view

    plan, route = asyncio.run(_plan_and_route(db, trip))
    seen = shared_view.for_visitor(TripWorkspace(trip=_lean(trip), plan=plan, route=route), trip)
    return {
        "workspace": seen.model_dump(by_alias=True, mode="json"),
        "memberIds": list(trip.trip_members),
        "rating": {"average": round(trip.rating_sum / trip.rating_count, 1) if trip.rating_count else None,
                   "count": trip.rating_count},
        "format": PREVIEW_FORMAT,
        "builtAt": datetime.now(timezone.utc),
    }


def read_preview(db: FirestoreClient, trip_id: str) -> Optional[dict[str, Any]]:
    """The stored preview (one read), or None when there's none of the current format."""
    snap = _preview_ref(db, trip_id).get()
    data = snap.to_dict() if snap.exists else None
    return data if isinstance(data, dict) and data.get("format") == PREVIEW_FORMAT else None


def store_preview(db: FirestoreClient, trip: TripOut) -> dict[str, Any]:
    doc = build_preview(db, trip)
    try:
        _preview_ref(db, trip.id).set(doc)
    except Exception as exc:  # shown all the same; built again next time
        logger.warning("Couldn't store trip %s's preview: %r", trip.id, exc)
    return doc


# --- Keeping them up to date ---

def refresh(db: FirestoreClient, trip_id: str) -> None:
    """Read the trip once, and bring its card and preview in line with it."""
    from app.services import browse

    snap = db.collection(TRIPS).document(trip_id).get()
    if not snap.exists:  # deleted
        drop_entry(db, trip_id)
        _preview_ref(db, trip_id).delete()
        browse.clear_listing()
        return
    trip = TripOut.model_validate({**(snap.to_dict() or {}), "id": trip_id})
    cost: Optional[float] = None
    if trip.is_public:  # the preview first: its plan's costs give the card its price
        preview = store_preview(db, trip)
        cost = trip_cost(((preview.get("workspace") or {}).get("plan") or {}).get("budget"))
    else:
        _preview_ref(db, trip_id).delete()
    if is_listed(trip):
        put_entry(db, trip, cost)
    else:
        drop_entry(db, trip_id)
    browse.clear_listing()  # this process reads the index again on its next request (others within LISTING_TTL_S)


def trip_changed(db: FirestoreClient, trip_id: Optional[str]) -> None:
    """A trip changed: refresh its card and preview in the background, once for changes DEBOUNCE_S apart."""
    if trip_id:
        background.submit(refresh, db, trip_id, key=f"trip:{trip_id}", delay=DEBOUNCE_S)


def _rating_changed(db: FirestoreClient, trip: TripOut, average: Optional[float], count: int) -> None:
    from app.services import browse

    if is_listed(trip):
        _chunk(db, trip.id).set({"trips": {trip.id: {"ratingAverage": average, "ratingCount": count}}}, merge=True)
    try:
        _preview_ref(db, trip.id).update({"rating": {"average": average, "count": count}})
    except Exception as exc:  # no preview stored yet: it's built with the rating
        logger.debug("No preview to rate for %s: %r", trip.id, exc)
    browse.clear_listing()


def rating_changed(db: FirestoreClient, trip: TripOut, average: Optional[float], count: int) -> None:
    """A trip was rated: its card and preview get the new average in the background (nothing else changed)."""
    background.submit(_rating_changed, db, trip, average, count)
