"""Places worth adding to a trip as stops of their own: cities, towns known for tourism and national parks (not single
activities), from the stored destination list (places/destinations.py, rated by places/destination_rules.py).

Found when the plan is made, and stored with it (api/service.py), so the planning page has them at once. Only
distances are worked out, over the list in memory: no searches (config `suggested_places`).

- A destination trip flies to its extra destinations: anything within destination_radius_km (600 mi) of any of its
  destinations, ranked by rating, less a little for how far it is.
- A road trip: the places whose edge is within off_route_km of the road (its stops and each night's town, in driving
  order), and the very best (top_min_score and up) within top_radius_km (200 mi) of any of those points; ranked by
  rating less a little for how far off the road, and listed in driving order.

Never the trip's own places again (its destinations, the cities the planner added), nor a city whose own area takes
one in, nor an excluded location. A city's whole area counts as the city (its extent: a road through Los Angeles'
suburbs passes Los Angeles). Where the list covers none of the trip (out at sea, or no list at all) there are none.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Any, Optional, Sequence

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place, Route, RouteLeg
from recommendation_system.places import PlacesClient
from recommendation_system.search.exclusions import PlacesToAvoid
from recommendation_system.search.round_trip import SIGHTS, draws_people, fame_points, famous_enough
from recommendation_system.search.route_frame import RouteFrame

logger = logging.getLogger(__name__)

@dataclass
class SuggestedPlace:
    place: Place
    kind: str  # "city" or "park"
    reason: str
    distance_km: float  # from the nearest destination (destination trip) or off the road (road trip)
    along_km: Optional[float] = None  # road trips: how far along the drive it lies

    @property
    def score(self) -> Optional[float]:
        """Its rating in the stored list (0-100), kept for showing and ranking."""
        return self.place.worth_score

    @property
    def tier(self) -> Optional[str]:
        return self.place.tier

    def to_json(self) -> dict[str, Any]:
        """As stored with the plan, and returned by GET /trips/{id}/suggested-places (SuggestedPlaceOut)."""
        p = self.place
        return {"placeId": p.id, "name": p.name, "latitude": p.location.lat, "longitude": p.location.lng,
                "kind": self.kind, "reason": self.reason, "summary": p.summary, "population": p.population,
                "distanceKm": self.distance_km, "alongKm": self.along_km, "score": p.worth_score, "tier": p.tier}


def reason_for(place: Place, pool: Sequence[Place], config: RecommenderConfig) -> str:
    """Why it's worth a stop, in a few words: what draws people there."""
    if place.worth_reason:
        return place.worth_reason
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
    return famous_enough(place, config) and draws_people(place, pool, config)[0]


def _rank(place: Place, km: float, per_km: float) -> float:
    park = 0.3 * (place.primary_type == "national_park" and place.worth_score is None)  # rated parks score as parks
    return fame_points(place) + park - per_km * km


def _kind(place: Place) -> str:
    return "park" if place.primary_type in SIGHTS else "city"


async def suggest_places(
    trip_type: str, stops: Sequence[LatLng], client: PlacesClient, config: RecommenderConfig,
    route: Optional[Sequence[LatLng]] = None, limit: Optional[int] = None, excluded: Optional[PlacesToAvoid] = None,
    nights: Sequence[LatLng] = (),
) -> Optional[list[SuggestedPlace]]:
    """The best places to add, best first (a road trip's in driving order); None when the stored list covers none of
    the trip (nothing is searched). `stops` are the trip's own places (its destinations, and any city the planner
    added); `nights`, a road trip's night towns; `route`, a road trip's road as driven, else the line through its
    stops and nights in the order given; `excluded`, the traveler's excluded locations, none of which is suggested."""
    cfg = config.suggested_places
    limit = limit or cfg.limit
    points = [*stops, *nights]
    covered = [p for p in points if await client.stored_destinations_cover(p)]
    if not stops or not covered:
        return None

    async def ask(center: LatLng, radius_km: float) -> list[Place]:
        if not await client.stored_destinations_cover(center):
            return []  # the stored list only: never a live search for a suggestion
        try:
            return await client.search_destinations(center, radius_km)
        except Exception as exc:  # a suggestion list that can't be read is just empty
            logger.warning("Suggested places search failed: %r", exc)
            return []

    async def gather(asks: Sequence[tuple[LatLng, float]]) -> list[Place]:
        seen: dict[str, Place] = {}
        for places in await asyncio.gather(*(ask(c, r) for c, r in asks)):
            for place in places:
                seen.setdefault(place.id, place)
        return list(seen.values())

    avoid = excluded or PlacesToAvoid()
    avoid_areas = await avoid.resolved_areas()

    def clear_of_stops(place: Place) -> bool:
        # not a stop again, nor a city whose own area takes in one of them (a trip to Irving is already in Dallas)
        gap = max(cfg.min_gap_from_stops_km, place.extent_km or 0.0)
        return all(geo.haversine_km(place.location, s) >= gap for s in stops) and avoid.allows(place, avoid_areas)

    found: list[SuggestedPlace] = []
    if trip_type == "destination":
        pool = await gather([(s, cfg.destination_radius_km) for s in stops])
        for place in pool:
            if not clear_of_stops(place) or not _worth_it(place, pool, config):
                continue
            km = min(geo.haversine_km(s, place.location) for s in stops)
            found.append(SuggestedPlace(place, _kind(place), reason_for(place, pool, config), round(km, 1)))
        found.sort(key=lambda s: -_rank(s.place, s.distance_km, cfg.destination_penalty_per_km))
        return found[:limit]

    line = list(route) if route and len(route) >= 2 else points
    if len(line) < 2:
        return []
    km = geo.cumulative_km(line)[-1]
    frame = RouteFrame.build(Route(polyline=line, legs=[RouteLeg(distance_km=km, duration_min=0.0)]),
                             config.road_trip.route_resolution_km)
    centers = [frame.line[0], *(p for p, _ in geo.sample_along(frame.line, cfg.route_search_every_km)), frame.line[-1]]
    pool = await gather([*((c, cfg.route_search_radius_km) for c in centers),
                         *((p, cfg.top_radius_km) for p in points)])
    for place in pool:
        if not clear_of_stops(place) or not _worth_it(place, pool, config):
            continue
        off, along = frame.locate(place.location)
        off = max(0.0, off - (place.extent_km or 0.0))  # how far off the road its edge is
        on_the_way = off <= cfg.off_route_km
        among_the_best = ((place.worth_score or 0) >= cfg.top_min_score
                          and min(geo.haversine_km(p, place.location) for p in points) <= cfg.top_radius_km)
        if not (on_the_way or among_the_best):
            continue
        found.append(SuggestedPlace(place, _kind(place), reason_for(place, pool, config), round(off, 1),
                                    round(along, 1)))
    found.sort(key=lambda s: -_rank(s.place, s.distance_km, cfg.road_penalty_per_km))
    return sorted(found[:limit], key=lambda s: s.along_km or 0.0)


def road_trip_path(stops: Sequence[LatLng], order: Optional[Sequence[int]], days: Sequence[Any]) -> list[LatLng]:
    """A road trip's road, as near as its plan says without routing it: its stops in driving order with each night's
    town (days' `overnight_location`) where the drive stops for the night, in the order the days come. Nights are on
    the road actually driven, so the line follows it closely enough to tell what is just off it."""
    order = list(order) if order else list(range(len(stops)))
    path: list[LatLng] = [stops[order[0]]] if order else []
    for day in days:
        here = None
        if getattr(day, "stop_index", None) is not None and day.stop_index < len(stops):
            here = stops[day.stop_index]
        elif getattr(day, "overnight_location", None) is not None:
            here = LatLng(day.overnight_location.lat, day.overnight_location.lng)
        if here is not None and (not path or geo.haversine_km(path[-1], here) > 1.0):
            path.append(here)
    last = stops[order[-1]] if order else None
    if last is not None and (not path or geo.haversine_km(path[-1], last) > 1.0):
        path.append(last)
    return path
