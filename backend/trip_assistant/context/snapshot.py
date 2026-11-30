"""Everything the assistant knows about one trip for one turn, read once from Firestore.

The trip doc and its plan (trips/{id}/days, trips/{id}/generation/latest) are read every turn: a few documents,
so the answer always reflects the plan as it stands. The ~1,000 scored places (trips/{id}/recommendations) are
read only when a question needs them (what's near somewhere), and kept in memory per plan generation, so asking
about nearby places again doesn't read them all again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any, Literal, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.schemas.trips import TripOut
from app.services.trip_costs import live_costs
from recommendation_system.api import service as plan_service
from recommendation_system.places.cache import TTLCache
from recommendation_system.schemas import Day, Recommendation
from recommendation_system.schemas.budget import BudgetSummary
from recommendation_system.schemas.itinerary import StopOut
from recommendation_system.storage import repository as plan_repo

# Where the planner used to put every stop when its place search failed (a placeholder plan, removed in Nov 2026:
# a failed generation now saves nothing). Plans saved before then are placeholder text, not real places, and must
# not be presented as the trip's itinerary.
FALLBACK_LOCATION = (39.8283, -98.5795)

# "ready": a real itinerary. "not_generated": no plan yet. "placeholder": the planner's no-data fallback.
PlanState = Literal["ready", "not_generated", "placeholder"]


@dataclass(frozen=True)
class TripSnapshot:
    trip: TripOut
    days: tuple[Day, ...]  # sorted by date
    latest: Optional[dict[str, Any]]  # generation/latest, when a generation completed
    stops: tuple[StopOut, ...]
    budget: Optional[BudgetSummary]
    excluded_ids: frozenset[str]
    excluded_names: frozenset[str]  # lowercased
    plan_state: PlanState
    # Changes when the trip's details or its schedule change (not when weather or photos are filled in): the key
    # for anything rendered from the plan.
    plan_version: str

    @property
    def trip_id(self) -> str:
        return self.trip.id

    @property
    def generated_at(self) -> Optional[str]:
        value = (self.latest or {}).get("generatedAt")
        return str(value) if value is not None else None

    def day(self, number: int) -> Optional[Day]:
        """Day `number` as the planner page shows it ("Day 1" is dayIndex 0)."""
        for day in self.days:
            if day.day_index + 1 == number:
                return day
        return None

    @property
    def day_numbers(self) -> list[int]:
        return [day.day_index + 1 for day in self.days]

    def stop_for(self, day: Day) -> Optional[StopOut]:
        if day.stop_index is None:
            return None
        return next((stop for stop in self.stops if stop.index == day.stop_index), None)

    def is_excluded(self, place_id: Optional[str], name: str, wikidata: Optional[str] = None,
                    town: Optional[str] = None) -> bool:
        """The traveler said not to suggest this place (the planner's own rule, service.list_recommendations)."""
        if place_id and place_id in self.excluded_ids:
            return True
        if wikidata and wikidata in self.excluded_ids:
            return True
        names = self.excluded_names
        return name.strip().lower() in names or bool(town and town.strip().lower() in names)


def _exclusions(trip: TripOut, latest: Optional[dict[str, Any]]) -> tuple[frozenset[str], frozenset[str]]:
    """Excluded places from the trip as it is now and from the request the plan was made with."""
    ids: set[str] = set()
    names: set[str] = set()
    for place in [*trip.excluded_locations, *trip.preferences.excluded_activities]:
        if place.place_id:
            ids.add(place.place_id)
        if place.name:
            names.add(place.name.strip().lower())
    request = (latest or {}).get("request") or {}
    excluded = request.get("excludedPlaces") or (request.get("preferences") or {}).get("excludedPlaces") or []
    excluded = [*excluded, *((request.get("preferences") or {}).get("excludedActivities") or [])]
    for place in excluded:
        if isinstance(place, dict):
            if place.get("placeId") or place.get("place_id"):
                ids.add(str(place.get("placeId") or place.get("place_id")))
            if place.get("name"):
                names.add(str(place["name"]).strip().lower())
    return frozenset(ids), frozenset(names)


def _is_placeholder(stops: Sequence[StopOut]) -> bool:
    return any((round(s.location.lat, 4), round(s.location.lng, 4)) == FALLBACK_LOCATION for s in stops)


def _plan_version(trip: TripOut, latest: Optional[dict[str, Any]], days: Sequence[Day]) -> str:
    """A hash of what the assistant reads from the plan: the schedule and the trip's details, not the weather,
    photos or descriptions that get filled in after planning."""
    schedule = [
        [
            day.date.isoformat(), day.day_index, day.kind, day.stop_name, day.overnight, day.drive_minutes,
            [[a.place_id, a.name, a.category, a.start_time, a.end_time, a.is_meal, a.must_visit, a.estimated_cost_usd]
             for a in day.activities],
        ]
        for day in days
    ]
    material = json.dumps(
        [trip.version, str((latest or {}).get("generatedAt")), schedule],
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha1(material.encode()).hexdigest()[:12]


def build_snapshot(trip: TripOut, days: Sequence[Day], latest: Optional[dict[str, Any]]) -> TripSnapshot:
    ordered = tuple(sorted(days, key=lambda d: d.date))
    stops = tuple(StopOut.model_validate(s) for s in (latest or {}).get("stops", []))
    excluded_ids, excluded_names = _exclusions(trip, latest)
    if not ordered:
        state: PlanState = "not_generated"
    elif _is_placeholder(stops):
        state = "placeholder"
    else:
        state = "ready"
    try:
        budget = plan_service.current_budget(latest, list(ordered), live_costs(trip)) if latest else None
    except Exception:  # an old or partial budget record shouldn't stop the assistant answering
        budget = None
    return TripSnapshot(
        trip=trip,
        days=ordered,
        latest=latest,
        stops=stops,
        budget=budget,
        excluded_ids=excluded_ids,
        excluded_names=excluded_names,
        plan_state=state,
        plan_version=_plan_version(trip, latest, ordered),
    )


async def load_trip_snapshot(db: FirestoreClient, trip: TripOut) -> TripSnapshot:
    # Generating a plan answers before Firestore has it; read the plan only once it's saved.
    await plan_service.wait_for_pending_save(trip.id)
    latest, days = await asyncio.gather(
        asyncio.to_thread(plan_repo.load_latest, db, trip.id),
        asyncio.to_thread(plan_repo.load_days, db, trip.id),
    )
    return build_snapshot(trip, days, latest)


# A trip's scored places, per generation. ~1,000 documents a trip: reading them for every question would spend
# the Firestore free tier (50,000 reads a day) in about 50 questions.
_places_cache: TTLCache[tuple[Recommendation, ...]] = TTLCache(ttl_s=30 * 60, max_items=16)


def clear_places_cache() -> None:
    _places_cache.clear()


def usable_places(snapshot: TripSnapshot, recs: Sequence[Recommendation]) -> tuple[Recommendation, ...]:
    """Scored places minus the ones the traveler excluded or that are closed for good."""
    return tuple(
        rec for rec in recs
        if not snapshot.is_excluded(rec.place_id, rec.name, rec.wikidata, rec.town)
        and (rec.business_status or "").upper() not in ("CLOSED", "CLOSED_PERMANENTLY")
    )


async def load_stored_places(db: FirestoreClient, snapshot: TripSnapshot) -> tuple[Recommendation, ...]:
    """Every scored place the plan stored (scheduled, suggested and below the suggestion bar), including ones the
    traveler excluded after it was made: an edit they ask for can put one of those back."""
    if snapshot.plan_state != "ready":
        return ()
    key = (snapshot.trip_id, snapshot.generated_at)
    if (hit := _places_cache.get(key)) is not None:
        return hit
    recs = tuple(await asyncio.to_thread(plan_repo.load_recommendations, db, snapshot.trip_id))
    _places_cache.put(key, recs)
    return recs


async def load_places(db: FirestoreClient, snapshot: TripSnapshot) -> tuple[Recommendation, ...]:
    """The trip's scored places, as usable_places (what's suggested and looked up)."""
    return usable_places(snapshot, await load_stored_places(db, snapshot))
