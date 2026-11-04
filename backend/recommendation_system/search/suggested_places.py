"""Places worth adding to a trip as stops of their own: cities and national parks (not single activities).

A destination trip is offered the ones within reach of its main destination (suggest_radius_km), as extra
destinations; a road trip, the ones just off the road it drives (max_off_route_km), as stops on the way. They come
from the same stored list and the same "worth a trip of its own" rules as a round trip's way home and the cities a
long road trip adds by itself (search/round_trip.py, search/en_route.py), so the suggestions cost no requests where
the list covers the trip (the United States). Elsewhere a live search for every trip opened is too slow and costly,
so none are offered there for now.
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Optional, Sequence

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place, Route, RouteLeg
from recommendation_system.places import PlacesClient
from recommendation_system.search.exclusions import PlacesToAvoid
from recommendation_system.search.round_trip import SIGHTS, draws_people
from recommendation_system.search.route_frame import RouteFrame

logger = logging.getLogger(__name__)

SUGGEST_RADIUS_KM = 250.0  # a destination trip: an extra destination a few hours away at most
MAX_OFF_ROUTE_KM = 50.0  # a road trip: a stop on the way, not a day's detour
MIN_GAP_FROM_STOPS_KM = 40.0  # not the trip's own stops (or their suburbs) again
ROUTE_SEARCH_EVERY_KM = 150.0
ROUTE_SEARCH_RADIUS_KM = 110.0
MAX_SUGGESTIONS = 10


@dataclass
class SuggestedPlace:
    place: Place
    kind: str  # "city" or "park"
    reason: str
    distance_km: float  # from the main destination (destination trip) or off the road (road trip)
    along_km: Optional[float] = None  # road trips: how far along the drive it lies


def reason_for(place: Place, pool: Sequence[Place], config: RecommenderConfig) -> str:
    """Why it's worth a stop, in a few words: what draws people there."""
    cfg = config.road_trip.round_trip
    if place.primary_type == "national_park":
        return "National park"
    if place.primary_type in SIGHTS:
        return "Famous sight"
    near = next((o for o in pool if o is not place and o.primary_type in SIGHTS
                 and geo.haversine_km(o.location, place.location) <= cfg.sight_near_km), None)
    if near is not None:
        return f"Near {near.name}"
    text = (place.summary or "").lower()
    if any(w in text for w in cfg.historic_words):
        return "Historic center"
    if (place.population or 0) >= cfg.large_city_population:
        return "Major city"
    return "Worth a visit"


def _worth_it(place: Place, pool: Sequence[Place], config: RecommenderConfig) -> bool:
    cfg = config.road_trip.round_trip
    bar = cfg.min_sight_notability if place.primary_type in SIGHTS else cfg.min_notability
    return place.notability >= bar and draws_people(place, pool, config)[0]


def _rank(place: Place, off_km: float) -> float:
    return math.log1p(place.notability) + 0.3 * (place.primary_type == "national_park") - 0.01 * off_km


async def suggest_places(
    trip_type: str, stops: Sequence[LatLng], client: PlacesClient, config: RecommenderConfig,
    route: Optional[Sequence[LatLng]] = None, limit: int = MAX_SUGGESTIONS, excluded: Optional[PlacesToAvoid] = None,
) -> Optional[list[SuggestedPlace]]:
    """The best places to add, best first; None when the trip is outside the stored list (nothing is searched).
    `stops` are the trip's own places (the main destination first on a destination trip); `route`, a road trip's
    road as driven (else the straight lines between its stops); `excluded`, the traveler's excluded locations, none
    of which is suggested."""
    if not stops or not await client.stored_destinations_cover(*stops):
        return None

    async def ask(center: LatLng, radius_km: float) -> list[Place]:
        try:
            return await client.search_destinations(center, radius_km)
        except Exception as exc:  # a suggestion list that can't be read is just empty
            logger.warning("Suggested places search failed: %r", exc)
            return []

    avoid = excluded or PlacesToAvoid()
    avoid_areas = await avoid.resolved_areas()

    def clear_of_stops(place: Place) -> bool:
        return (all(geo.haversine_km(place.location, s) >= MIN_GAP_FROM_STOPS_KM for s in stops)
                and avoid.allows(place, avoid_areas))

    found: list[SuggestedPlace] = []
    if trip_type == "destination":
        hub = stops[0]
        pool = await ask(hub, SUGGEST_RADIUS_KM)
        for place in pool:
            if not clear_of_stops(place) or not _worth_it(place, pool, config):
                continue
            km = geo.haversine_km(hub, place.location)
            found.append(SuggestedPlace(place, "park" if place.primary_type in SIGHTS else "city",
                                        reason_for(place, pool, config), round(km, 1)))
        found.sort(key=lambda s: -_rank(s.place, s.distance_km / 5))
        return found[:limit]

    line = list(route) if route and len(route) >= 2 else list(stops)
    if len(line) < 2:
        return []
    km = geo.cumulative_km(line)[-1]
    frame = RouteFrame.build(Route(polyline=line, legs=[RouteLeg(distance_km=km, duration_min=0.0)]),
                             config.road_trip.route_resolution_km)
    centers = [frame.line[0], *(p for p, _ in geo.sample_along(frame.line, ROUTE_SEARCH_EVERY_KM)), frame.line[-1]]
    seen: dict[str, Place] = {}
    for places in await asyncio.gather(*(ask(c, ROUTE_SEARCH_RADIUS_KM) for c in centers)):
        for place in places:
            seen.setdefault(place.id, place)
    pool = list(seen.values())
    for place in pool:
        if not clear_of_stops(place) or not _worth_it(place, pool, config):
            continue
        off, along = frame.locate(place.location)
        if off > MAX_OFF_ROUTE_KM:
            continue
        found.append(SuggestedPlace(place, "park" if place.primary_type in SIGHTS else "city",
                                    reason_for(place, pool, config), round(off, 1), round(along, 1)))
    found.sort(key=lambda s: -_rank(s.place, s.distance_km))
    return sorted(found[:limit], key=lambda s: s.along_km or 0.0)
