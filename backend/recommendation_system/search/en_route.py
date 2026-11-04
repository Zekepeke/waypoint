"""Cities worth a stop on the way: a road trip with days to spare gets the best ones just off its route as stops.

The route the traveler's own places give is searched for places worth a trip of their own (the same stored list and
rules as a round trip's way home, search/round_trip.py), close to the road and well apart from every stop. How many
are added follows the days the trip has to spare, after keep_spare_days for the traveler's own stops
(road_trip.en_route.days_per_city each, at most max_cities). They
are stops the planner added, like a return anchor: a stay only where the traveler's own stops leave room
(scheduling/road_trip.allocate_days), else the best sight there on the day the road passes.
"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place, ResolvedStop, Route, driving_days
from recommendation_system.places import PlacesClient
from recommendation_system.search.exclusions import PlacesToAvoid
from recommendation_system.search.round_trip import anchor_stop, draws_people, fame_points, famous_enough
from recommendation_system.search.route_frame import RouteFrame

logger = logging.getLogger(__name__)


def spare_days(day_count: int, route: Route, stays: int, max_drive_hours: float, min_days_per_stop: int,
               overrun_min: float = 0.0) -> int:
    """Days the trip has beyond driving the route (at most max_drive_hours a day, as the scheduler counts them:
    domain.driving_days) and a night at each of `stays`."""
    minutes = sum(leg.duration_min for leg in route.legs)
    driving = driving_days(minutes, max_drive_hours * 60, overrun_min)
    return day_count - driving - stays * min_days_per_stop


def pick_en_route_cities(
    candidates: list[Place], frame: RouteFrame, stops: list[LatLng], count: int, config: RecommenderConfig,
) -> list[tuple[float, Place]]:
    """The best `count` cities near the road ((road km from the start, place), in road order): worth a trip of their
    own (as a return anchor is), at most max_off_route_km off the road, min_gap_from_stops_km from every stop and
    min_gap_km from each other."""
    cfg = config.road_trip.en_route
    rt_cfg = config.road_trip.round_trip
    scored: list[tuple[float, float, Place]] = []
    for place in candidates:
        is_city = place.primary_type == "city" or (place.population or 0) >= rt_cfg.min_population
        if not is_city or not famous_enough(place, config):
            continue
        worth, near_sight = draws_people(place, candidates, config)
        if not worth:
            continue
        reach = place.extent_km or 0.0  # a big city's own area: its edge is what's near a stop or the road
        if any(geo.haversine_km(place.location, s) < max(cfg.min_gap_from_stops_km, reach) for s in stops):
            continue
        off, along = frame.locate(place.location)
        off = max(0.0, off - reach)
        if off > cfg.max_off_route_km:
            continue
        score = fame_points(place) + 0.4 * near_sight
        score += 0.3 * ((place.population or 0) >= rt_cfg.large_city_population) - 0.02 * off
        scored.append((score, along, place))
    chosen: list[tuple[float, Place]] = []
    for _, along, place in sorted(scored, key=lambda s: (-s[0], s[2].name)):
        if len(chosen) >= count:
            break
        if all(geo.haversine_km(place.location, other.location) >= cfg.min_gap_km for _, other in chosen):
            chosen.append((along, place))
    return sorted(chosen, key=lambda c: c[0])


def insert_in_order(order: list[int], legs_at: list[tuple[int, int]]) -> list[int]:
    """`order` with each (leg index, stop) put inside its leg (between order[leg] and order[leg + 1]), in the order
    given (road order)."""
    out = [order[0]]
    for leg in range(len(order) - 1):
        out += [stop for at, stop in legs_at if at == leg]
        out.append(order[leg + 1])
    return out


async def add_en_route_cities(
    stops: list[ResolvedStop], order: list[int], spots: list[int], route: Route, day_count: int,
    max_drive_hours: float, client: PlacesClient, config: RecommenderConfig, stays: int,
    excluded: Optional[PlacesToAvoid] = None,
) -> Optional[tuple[list[ResolvedStop], list[int], list[int], str]]:
    """(stops, order, spots, note for the traveler) with cities worth a stop added along the route, or None when the
    trip has no days to spare for one, its route is short, or there is none. `stays` is how many places already
    get a night (the traveler's stopping spots and destination)."""
    cfg = config.road_trip.en_route
    if not cfg.enabled or len(route.polyline) < 2:
        return None
    if sum(leg.distance_km for leg in route.legs) < cfg.min_route_km:
        return None
    spare = spare_days(day_count, route, stays, max_drive_hours, config.road_trip.min_days_per_stop,
                       config.road_trip.drive_overrun_min)
    count = min(cfg.max_cities, (spare - cfg.keep_spare_days) // max(1, cfg.days_per_city))
    if count <= 0:
        return None
    points = [s.location for s in stops]
    if not config.road_trip.round_trip.search_outside_stored_regions and not await client.stored_destinations_cover(
            *points):
        return None  # no stored list of places here, and a live search for each stretch of road is too costly

    frame = RouteFrame.build(route, config.road_trip.route_resolution_km)
    centers = [frame.line[0], *(p for p, _ in geo.sample_along(frame.line, cfg.search_every_km)), frame.line[-1]]

    async def ask(center: LatLng) -> list[Place]:
        try:
            return await client.search_destinations(center, cfg.search_radius_km)
        except Exception as exc:  # a stretch without an answer just gets no city
            logger.warning("En-route city search failed: %r", exc)
            return []

    found: dict[str, Place] = {}
    for places in await asyncio.gather(*(ask(c) for c in centers)):
        for place in places:
            found.setdefault(place.id, place)
    candidates = list(found.values())
    if excluded is not None:
        candidates = await excluded.keep(candidates)  # never a city the traveler excluded
    chosen = pick_en_route_cities(candidates, frame, points, count, config)
    if not chosen:
        return None

    new_stops = list(stops)
    legs_at: list[tuple[int, int]] = []
    for along, place in chosen:
        stop = anchor_stop(place, stops[0], len(new_stops), config)
        new_stops.append(stop)
        legs_at.append((min(frame.leg_of(along), len(order) - 2), stop.index))
    names = [place.name for _, place in chosen]
    listed = names[0] if len(names) == 1 else ", ".join(names[:-1]) + f" and {names[-1]}"
    note = (f"{listed} {'is' if len(names) == 1 else 'are'} on the way and worth a stop, and the trip has days to "
            "spare, so the plan stops there too.")
    return new_stops, insert_in_order(order, legs_at), [*spots, *(s for _, s in legs_at)], note
