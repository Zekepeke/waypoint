"""Writes the premade trips to Firestore. Safe to run again: every document has a fixed id and is replaced whole,
days that are no longer in a trip are removed, and a road trip's stored route is only recomputed when its stops
changed. Nothing else is touched (a trip's other subcollections, real users' trips).

Run it through scripts/seed_premade_trips.py, which names the target project and asks before writing."""

from __future__ import annotations

import json
import logging
import math
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.premade import build
from app.premade.constants import FEATURED, FEATURED_DOC, SYSTEM_OWNER_UID, SYSTEM_OWNER_USERNAME
from app.premade.data import TRIPS, PremadeTrip
from app.repositories import trip_versions as versions, trips as trips_repo, users as users_repo
from app.repositories.member_records import MEMBERS
from app.schemas.places import TripRouteResult, TripRouteStop
from app.schemas.trips import TripOut
from app.services.trips import _stops_key
from recommendation_system.schemas import Day, StopOut

logger = logging.getLogger(__name__)

# (lat, lng) of each stop in order -> the driving route through them, as stored with a trip (TripRouteResult without
# its trip id), or None when it can't be computed.
RouteFn = Callable[[list[tuple[float, float]]], Awaitable[Optional[dict]]]


class SeedError(RuntimeError):
    pass


@dataclass
class TripReport:
    trip_id: str
    name: str
    days: int
    visits: int
    stale_days_removed: int = 0
    route: str = "not needed"  # "stored", "kept", "missing" or "not needed"


@dataclass
class SeedReport:
    trips: list[TripReport] = field(default_factory=list)


def validate(trip: PremadeTrip) -> None:
    """Build the trip's documents and check them against the models the API reads them with. Raises on a mistake."""
    now = datetime.now(timezone.utc)
    TripOut.model_validate(build.trip_doc(trip, now))
    for doc in build.day_docs(trip).values():
        Day.model_validate(doc)
    for stop in build.stop_docs(trip):
        StopOut.model_validate(stop)
    for plan in trip.days:
        if not 0 <= plan.stop < len(trip.stops):
            raise SeedError(f"{trip.trip_id}: day {plan.title!r} refers to stop {plan.stop}, which doesn't exist")
        if not plan.visits:
            raise SeedError(f"{trip.trip_id}: day {plan.title!r} has no visits")


def plan(trips: tuple[PremadeTrip, ...] = TRIPS) -> SeedReport:
    """What a run would write, without a database: validates everything."""
    report = SeedReport()
    for trip in trips:
        validate(trip)
        report.trips.append(TripReport(trip.trip_id, trip.name, len(trip.days), build.visit_count(trip),
                                       route="to be stored" if trip.trip_type == "road_trip" else "not needed"))
    return report


def route_stops(trip: PremadeTrip) -> tuple[list[tuple[float, float]], list[TripRouteStop]]:
    """The stops as the trip page's route read finds them in generation/latest (see services/trips.get_trip_route)."""
    coords = [(s.lat, s.lng) for s in trip.stops]
    items = [TripRouteStop(name=s.name, place_id=None, latitude=s.lat, longitude=s.lng) for s in trip.stops]
    return coords, items


# A premade trip's route is read on every visit, so it is stored lighter than a traveler's: the line is simplified to
# within this many meters of the driven one (invisible at the zoom a whole trip is viewed at), and, since a document
# can't hold more than ~900 KB, the tolerance doubles until it fits. Route 66 (2,400 miles) is too big otherwise.
ROUTE_TOLERANCE_M = 30.0
ROUTE_MAX_BYTES = 400_000


def simplify_points(points: list[dict], tolerance_m: float) -> list[dict]:
    """Douglas-Peucker: drop points within `tolerance_m` of the line between the ones kept. First and last stay."""
    if len(points) < 3:
        return list(points)
    mean_lat = math.radians(sum(p["lat"] for p in points) / len(points))
    xy = [(math.radians(p["lng"]) * math.cos(mean_lat) * 6_371_000, math.radians(p["lat"]) * 6_371_000) for p in points]

    def distance(i: int, a: int, b: int) -> float:
        (x, y), (x1, y1), (x2, y2) = xy[i], xy[a], xy[b]
        dx, dy = x2 - x1, y2 - y1
        if dx == 0 and dy == 0:
            return math.hypot(x - x1, y - y1)
        t = max(0.0, min(1.0, ((x - x1) * dx + (y - y1) * dy) / (dx * dx + dy * dy)))
        return math.hypot(x - (x1 + t * dx), y - (y1 + t * dy))

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]
    while stack:
        a, b = stack.pop()
        far, far_at = 0.0, -1
        for i in range(a + 1, b):
            d = distance(i, a, b)
            if d > far:
                far, far_at = d, i
        if far > tolerance_m and far_at != -1:
            keep[far_at] = True
            stack.extend([(a, far_at), (far_at, b)])
    return [p for p, k in zip(points, keep) if k]


def _write_system_user(db: FirestoreClient, now: datetime) -> None:
    username_ref = db.collection(users_repo.USERNAMES).document(SYSTEM_OWNER_USERNAME)
    taken = username_ref.get()
    if taken.exists and (taken.to_dict() or {}).get("uid") != SYSTEM_OWNER_UID:
        raise SeedError(
            f"The username {SYSTEM_OWNER_USERNAME!r} belongs to another account. "
            "Rename the system account in app/premade/constants.py before seeding."
        )
    db.collection(users_repo.USERNAMES).document(SYSTEM_OWNER_USERNAME).set({"uid": SYSTEM_OWNER_UID, "createdAt": now})
    db.collection(users_repo.USERS).document(SYSTEM_OWNER_UID).set(build.user_doc(now))
    users_repo.forget_profile(SYSTEM_OWNER_UID)


def _write_trip(db: FirestoreClient, trip: PremadeTrip, now: datetime) -> int:
    """Replace the trip's documents in one batch; returns how many old day documents were removed."""
    ref = db.collection(trips_repo.TRIPS).document(trip.trip_id)
    existing = ref.get()
    doc = build.trip_doc(trip, now)
    if existing.exists:  # a re-run keeps the trip's original creation time
        doc["createdAt"] = (existing.to_dict() or {}).get("createdAt", now)

    days = build.day_docs(trip)
    doc.update(_derived(trip, days, now))
    day_col = ref.collection("days")
    stale = [d for d in day_col.list_documents() if d.id not in days]

    batch = db.batch()
    batch.set(ref, doc)
    batch.set(ref.collection(MEMBERS).document(SYSTEM_OWNER_UID), build.member_doc(now))
    batch.set(versions.live_state_ref(ref), versions.live_state(0, now, SYSTEM_OWNER_UID))
    batch.set(ref.collection("generation").document("latest"), build.generation_doc(trip, now))
    for day_id, day in days.items():
        batch.set(day_col.document(day_id), day)
    for old in stale:
        batch.delete(old)
    batch.commit()
    return len(stale)


def _derived(trip: PremadeTrip, days: dict[str, dict], now: datetime) -> dict[str, object]:
    """What a trip keeps about its plan (styles, map points, costs), worked out now as a read of the plan would
    (recommendation_system/api/service.py remember_trip_styles), so no visitor's first view writes it."""
    from app.services.trip_preview import map_points
    from recommendation_system.api.service import current_budget
    from recommendation_system.budget.summary import daily_cost_usd, total_cost_usd
    from recommendation_system.config import get_recommender_config
    from recommendation_system.trip_styles import derive_styles

    plan = [Day.model_validate(d) for d in days.values()]
    latest = build.generation_doc(trip, now)
    fields: dict[str, object] = {"derivedStyles": derive_styles(plan, get_recommender_config()),
                                 "mapPoints": map_points(latest, False)}
    cost = daily_cost_usd(plan, float(latest.get("transitPerDayUsd") or 0.0))
    if cost is not None:
        fields["dailyCostUsd"] = cost
    total = total_cost_usd(current_budget(latest, plan, None))
    if total is not None:
        fields["costUsd"] = total
    return fields


async def _store_route(db: FirestoreClient, trip: PremadeTrip, route_fn: Optional[RouteFn]) -> str:
    """Compute and keep a road trip's route so that no visitor's first view has to (that view would write it)."""
    coords, items = route_stops(trip)
    key = _stops_key(coords, items)
    saved = trips_repo.load_saved_route(db, trip.trip_id)
    if saved and saved.get("stopsKey") == key:
        return "kept"
    if route_fn is None:
        return "missing"
    route = await route_fn(coords)
    if route is None:
        return "missing"
    result = TripRouteResult.model_validate({**route, "tripId": trip.trip_id, "stops": items})
    data = result.model_dump(by_alias=True, mode="json", exclude={"trip_id"})
    tolerance = ROUTE_TOLERANCE_M
    full_points = data["points"]
    while True:
        data["points"] = simplify_points(full_points, tolerance)
        size = len(json.dumps(data))
        if size <= ROUTE_MAX_BYTES or tolerance > 5_000:
            break
        tolerance *= 2
    trips_repo.save_route(db, trip.trip_id, key, data, size)
    # save_route skips a route too big for a document without saying so: check it is really there.
    after = trips_repo.load_saved_route(db, trip.trip_id)
    if not after or after.get("stopsKey") != key:
        raise SeedError(f"{trip.trip_id}: the route is {size} bytes, too big to store even simplified")
    logger.info("stored %s's route: %d of %d points, %d bytes", trip.trip_id, len(data["points"]), len(full_points), size)
    return "stored"


async def seed(
    db: FirestoreClient,
    trips: tuple[PremadeTrip, ...] = TRIPS,
    *,
    route_fn: Optional[RouteFn] = None,
    now: Optional[datetime] = None,
) -> SeedReport:
    """Write the system account, every trip and the landing page's summary. A road trip with no `route_fn` is
    written without its route (reported as "missing"): its first view would then compute and store it."""
    for trip in trips:
        validate(trip)
    now = now or datetime.now(timezone.utc)
    _write_system_user(db, now)
    report = SeedReport()
    for trip in trips:
        removed = _write_trip(db, trip, now)
        entry = TripReport(trip.trip_id, trip.name, len(trip.days), build.visit_count(trip), stale_days_removed=removed)
        if trip.trip_type == "road_trip":
            entry.route = await _store_route(db, trip, route_fn)
        report.trips.append(entry)
        logger.info("seeded %s", trip.trip_id)
    # Last, so the landing page never lists a trip that isn't there yet.
    db.collection(FEATURED).document(FEATURED_DOC).set(build.featured_doc(trips, now))
    return report
