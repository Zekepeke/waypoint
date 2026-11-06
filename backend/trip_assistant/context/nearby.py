"""Real places near a spot, with straight-line distance and whether they're open at a given day and time.

Candidates come from the trip's own scored places (every place the planner found and kept: hundreds per trip, free
to read once cached) plus, when only open places are wanted and TomTom is configured, TomTom's restaurants, cafes,
bars and shops nearby that the trip doesn't have. The trip's places come first; TomTom's fill what's left, marked
on_trip false. A TomTom place gets a place_id (so the answer links it) only once it's saved for its card
(context/live_places.py): a link never opens a card that doesn't exist.

The trip's own places always keep the hours stored with the plan, which are the hours the trip page shows and the
schedule was built around (OSM's, or TomTom's filled in during planning). A live TomTom result for one of them is
ignored rather than allowed to disagree with the card. Hours are never assumed: a place with no hours listed is
"unknown", and is left out of "open now" answers but counted, so the assistant can say how many more there may be.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from recommendation_system.domain.place import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.schemas import Recommendation
from trip_assistant.context.anchors import Anchor
from trip_assistant.context.hours import Periods, hours_on, is_open_at, periods_for
from trip_assistant.context.snapshot import TripSnapshot
from recommendation_system.places.tomtom import HOURS_CATEGORIES, LivePlace, TomTomHours, same_place
from recommendation_system.places.tomtom import SOURCE as TOMTOM
from trip_assistant.context.views import Facts, compact, scheduled_at

DEFAULT_RADIUS_KM = 1.5
MAX_RADIUS_KM = 5.0
DEFAULT_LIMIT = 8
# Never offered as "nearby": lodging (no hotels in plans yet) and the planner's meal placeholders.
_SKIP_CATEGORIES = frozenset({"lodging", "meal"})


@dataclass(frozen=True)
class NearbyPlace:
    place_id: str
    name: str
    category: str
    location: LatLng
    address: Optional[str]
    periods: Optional[Periods]
    hours_source: Optional[str]
    on_trip: bool = True  # one of the trip's scored places (False: a TomTom result the trip doesn't have)

    def distance_km(self, anchor: Anchor) -> float:
        return haversine_km(anchor.location, self.location)


@dataclass
class NearbyResult:
    anchor: Anchor
    day_date: Optional[date]
    start: Optional[str]
    end: Optional[str]
    places: list[tuple[NearbyPlace, float]] = field(default_factory=list)  # (place, distance_km), nearest first
    unknown_hours: int = 0  # matching places left out because their hours aren't listed
    closed: int = 0
    tomtom_used: bool = False
    tomtom_failed: bool = False


def _hours_label(source: Optional[str]) -> str:
    return "TomTom (typical week)" if source == TOMTOM else "OpenStreetMap"


def _from_stored(rec: Recommendation) -> NearbyPlace:
    periods = periods_for(rec.opening_hours, rec.opening_periods)
    return NearbyPlace(
        place_id=rec.place_id,
        name=rec.name,
        category=rec.category,
        location=LatLng(rec.location.lat, rec.location.lng),
        address=rec.address,
        periods=periods,
        hours_source=_hours_label(rec.hours_source) if periods is not None else None,
    )


def _from_live(place: LivePlace) -> NearbyPlace:
    return NearbyPlace(
        place_id=place.id,
        name=place.name,
        category=place.category,
        location=place.location,
        address=place.address,
        periods=place.periods,
        hours_source="TomTom (typical week)" if place.periods is not None else None,
        on_trip=False,
    )


def _add_live(stored: list[NearbyPlace], live: Sequence[LivePlace], snapshot: TripSnapshot) -> list[NearbyPlace]:
    """The trip's places, plus TomTom's that aren't among them. A TomTom result for a place the trip has is dropped:
    the trip's place keeps the hours its card shows."""
    merged = list(stored)
    for live_place in live:
        if snapshot.is_excluded(None, live_place.name):
            continue
        if any(same_place(p.name, p.location, live_place) for p in stored):
            continue
        merged.append(_from_live(live_place))
    return merged


def wants_hours(categories: Sequence[str]) -> bool:
    """Whether TomTom can add hours for these categories (none given: it can, for food and drink)."""
    return not categories or bool(set(categories) & HOURS_CATEGORIES)


async def places_near(
    snapshot: TripSnapshot,
    stored: Sequence[Recommendation],
    anchor: Anchor,
    *,
    day_date: Optional[date] = None,
    start: Optional[str] = None,
    end: Optional[str] = None,
    categories: Sequence[str] = (),
    radius_km: float = DEFAULT_RADIUS_KM,
    open_only: bool = True,
    limit: int = DEFAULT_LIMIT,
    tomtom: Optional[TomTomHours] = None,
) -> NearbyResult:
    """Places within radius_km of the anchor: the trip's own nearest first, then TomTom's. With a date (and
    optionally a time), open_only keeps only places known to be open then (at that time, or at some point that
    day); only then is TomTom asked, for the hours OSM lacks."""
    radius = min(max(radius_km, 0.1), MAX_RADIUS_KM)
    wanted = set(categories)
    result = NearbyResult(anchor=anchor, day_date=day_date, start=start, end=end)

    candidates = [
        _from_stored(rec) for rec in stored
        if rec.place_id != anchor.place_id
        and rec.category not in _SKIP_CATEGORIES
        and (not wanted or rec.category in wanted)
        and haversine_km(anchor.location, LatLng(rec.location.lat, rec.location.lng)) <= radius
    ]
    if (tomtom is not None and tomtom.configured and open_only and day_date is not None
            and wants_hours(categories)):
        live = await tomtom.nearby(anchor.location, radius, frozenset(wanted))
        if live is None:
            result.tomtom_failed = True
        else:
            result.tomtom_used = True
            live = [
                p for p in live
                if (not wanted or p.category in wanted) and haversine_km(anchor.location, p.location) <= radius
            ]
            candidates = _add_live(candidates, live, snapshot)

    kept: list[tuple[NearbyPlace, float]] = []
    for place in candidates:
        if open_only and day_date is not None:
            if start is not None:
                state = is_open_at(place.periods, day_date, start, end)
            else:
                spans = hours_on(place.periods, day_date)
                state = None if spans is None else bool(spans)
            if state is None:
                result.unknown_hours += 1
                continue
            if not state:
                result.closed += 1
                continue
        kept.append((place, place.distance_km(anchor)))
    kept.sort(key=lambda pair: (not pair[0].on_trip, pair[1]))
    result.places = kept[:limit]
    return result


def nearby_view(snapshot: TripSnapshot, result: NearbyResult, *, link_off_trip: bool = False) -> Facts:
    """The result as the tool returns it. `link_off_trip`: TomTom's places were saved for their cards, so they keep
    their place_id and can be linked."""
    when = None
    if result.day_date is not None:
        when = result.day_date.strftime("%A %Y-%m-%d")
        if result.start:
            when += f" at {result.start}" + (f"-{result.end}" if result.end else "")
    places = []
    for place, distance in result.places:
        hours = hours_on(place.periods, result.day_date) if result.day_date else None
        places.append(compact({
            "place_id": place.place_id if place.on_trip or link_off_trip else None,
            "name": place.name,
            "category": place.category,
            "distance_km": round(distance, 2),
            "address": place.address,
            "hours_that_day": (hours or ["closed"]) if hours is not None else "not listed",
            "hours_source": place.hours_source,
            "on_itinerary": scheduled_at(snapshot, place.place_id) or None,
            "on_trip": None if place.on_trip else False,
        }))
    notes = []
    if any(not place.on_trip for place, _ in result.places):
        notes.append("Places with on_trip false come from TomTom and aren't among the trip's places.")
    if result.unknown_hours:
        notes.append(f"{result.unknown_hours} more matching places nearby have no hours listed, so they're left out.")
    if result.tomtom_failed:
        notes.append("Live hours for restaurants and bars couldn't be fetched; hours are OpenStreetMap's only.")
    return {
        **compact({"near": result.anchor.label, "when": when, "distance": "straight-line"}),
        "found": len(places),
        "places": places,  # kept even when empty: "nothing found" is an answer
        **compact({"closed_then": result.closed or None, "notes": notes}),
    }
