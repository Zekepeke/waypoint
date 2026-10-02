"""Road trip: the drive is the trip. A corridor follows the whole route, and that's where stops come from.

- Corridor: circles along the route, spaced so together they cover a continuous band detour_km either
  side of the road. Each gets one activity and one meal search, so roadside sights and places to eat
  are found the whole way, not just in the cities.
- Stopping spots (the stops the traveler listed between start and end): a full bubble grid with landmark
  and food searches, like a destination trip; they're the only places that get city-style planning.
- Along the chosen route, every route_query_every_km: a "famous roadside attractions" and a "best local
  restaurants" text search, so roadside icons and local food get the same "top sight" / "local pick"
  credit city places get; and a hotel search every lodging_every_km, used to end driving days in towns.
- Start: one landmark search (its meals come from the corridor circle there). End: its landmark and food
  searches, for a little to do on arrival. The traveler usually knows these places.
- Route: the fastest, or with preferences.routeStyle = scenic, the leg alternatives with the most to see
  (sampled with the attraction search) that are at most scenic_max_extra_time slower.

Each place found is tagged with where it sits: inside a stopping spot ("stop:<i>"), in the starting
city ("start"), in the destination ("end"), or along the road ("route", with its km from the start).
"""

from __future__ import annotations

import asyncio
import logging
import math
from dataclasses import dataclass
from typing import Callable, Optional

from app.errors import PlacesUnavailable
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, Candidate, LatLng, Place, ResolvedStop, Route, SearchArea, SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import (
    CandidateCollector,
    activity_types,
    cover_stop,
    detour_km,
    effective_styles,
    food_areas,
    landmark_areas,
    mark_area,
    resolve_stop,
    road_trip_roles,
    run_searches,
    stop_locator,
)


logger = logging.getLogger(__name__)

COARSE_STEP = 25  # every 25th point of the thinned route (~50 km apart) narrows where to project


@dataclass
class RouteFrame:
    """The route thinned for fast projection, and a scale from polyline km to road km."""

    line: list[LatLng]
    cum: list[float]
    road_per_line_km: float  # Routes' leg distances follow the roads; the polyline is a little shorter
    leg_starts_km: list[float]  # road km where each leg begins

    @classmethod
    def build(cls, route: Route, resolution_km: float) -> "RouteFrame":
        line = geo.thin(route.polyline, resolution_km)
        cum = geo.cumulative_km(line)
        road = sum(leg.distance_km for leg in route.legs)
        starts = [0.0]
        for leg in route.legs[:-1]:
            starts.append(starts[-1] + leg.distance_km)
        return cls(line, cum, road / cum[-1] if cum[-1] > 0 else 1.0, starts)

    def locate(self, point: LatLng) -> tuple[float, float]:
        """(km off the route, road km from the start of the trip).

        Projecting onto every segment of a long route is slow, so first find the two nearest coarse
        points (two, in case the road passes by twice) and only project onto the road around them."""
        coarse = range(0, len(self.line), COARSE_STEP)
        nearest = sorted(coarse, key=lambda i: geo.haversine_km(point, self.line[i]))[:2]
        segments = sorted({s for i in nearest
                           for s in range(max(0, i - COARSE_STEP), min(len(self.line) - 1, i + COARSE_STEP))})
        off, along = geo.project_onto_route(point, self.line, self.cum, segments or None)
        return off, along * self.road_per_line_km

    def leg_of(self, road_km: float) -> int:
        return max(i for i, start in enumerate(self.leg_starts_km) if start <= road_km + 1e-9)


def corridor_areas(frame: RouteFrame, half_width_km: float, acts: list[str], meals: list[str],
                   skip: list[ResolvedStop], config: RecommenderConfig) -> list[SearchArea]:
    """Circles every 2 * half_width km along the route with radius half_width * sqrt(2): neighbors overlap
    just enough to cover a continuous band half_width either side of the road. Circles centered inside a
    stopping spot are skipped; its bubble grid already covers it."""
    radius = min(half_width_km * math.sqrt(2), config.search.max_radius_km)
    spacing = 2 * half_width_km
    points = [(frame.line[0], 0.0)] + geo.sample_along(frame.line, spacing)
    if frame.cum[-1] - points[-1][1] > spacing / 2:
        points.append((frame.line[-1], frame.cum[-1]))
    areas: list[SearchArea] = []
    for point, km in points:
        if any(s.area_bounds and geo.within(s.area_bounds, point) for s in skip):
            continue
        label = f"route km {km * frame.road_per_line_km:.0f}"
        areas.append(SearchArea(point, radius, acts, "route", f"{label} activities"))
        areas.append(SearchArea(point, radius, meals, "route", f"{label} meals"))
    return areas


def _spaced_points(frame: RouteFrame, every_km: float) -> list[tuple[LatLng, float]]:
    """Points every every_km along the route, starting half an interval in (so not in the starting city)."""
    return geo.sample_along(frame.line, every_km / 2)[::2] or [(frame.line[len(frame.line) // 2], frame.cum[-1] / 2)]


def route_text_areas(frame: RouteFrame, config: RecommenderConfig, attractions: bool = True,
                     every_km: Optional[float] = None) -> list[SearchArea]:
    """Text searches spaced along the route: famous roadside attractions (flagged as top sights) and best
    local restaurants (flagged as local picks)."""
    rt = config.road_trip
    radius = min(rt.route_query_radius_km, config.search.max_radius_km)
    areas: list[SearchArea] = []
    for point, km in _spaced_points(frame, every_km or rt.route_query_every_km):
        label = f"route km {km * frame.road_per_line_km:.0f}"
        if attractions:
            areas.append(SearchArea(point, radius, [], "route", f"{label} attractions",
                                    text_query=rt.route_attraction_query))
        areas.append(SearchArea(point, radius, [], "route", f"{label} food", text_query=rt.route_food_query,
                                food=True))
    return areas


def lodging_areas(frame: RouteFrame, config: RecommenderConfig) -> list[SearchArea]:
    """Hotel searches along the route, so driving days can end in towns with somewhere to stay."""
    rt = config.road_trip
    radius = min(rt.lodging_every_km / 2 + 10, config.search.max_radius_km)
    return [SearchArea(point, radius, rt.lodging_types, "route", f"route km {km * frame.road_per_line_km:.0f} lodging")
            for point, km in _spaced_points(frame, rt.lodging_every_km)]


def _appeal(place: Place) -> float:
    """How much a sight adds to a drive: rating above 3.5, weighted by how many people rated it."""
    return max(0.0, (place.rating or 0.0) - 3.5) * math.log1p(place.user_rating_count)


async def _scenic_leg(
    client: PlacesClient, origin: LatLng, destination: LatLng, half_width: float, config: RecommenderConfig,
) -> tuple[Route, list[tuple[SearchArea, list[Place]]]]:
    """The leg route with the most to see along it, among Google's alternatives and an avoid-highways route,
    if at most scenic_max_extra_time slower than the fastest. Returns it with its sampled attractions."""
    rt = config.road_trip
    options = await client.compute_leg_routes(origin, destination, alternatives=True)
    try:
        options += await client.compute_leg_routes(origin, destination, avoid_highways=True)
    except PlacesUnavailable:
        logger.warning("Avoid-highways route unavailable; comparing Google's alternatives only")
    if not options:
        raise PlacesUnavailable()
    fastest = min(r.legs[0].duration_min for r in options)
    allowed = [r for r in options if r.legs[0].duration_min <= fastest * (1 + rt.scenic_max_extra_time)]
    frames = [RouteFrame.build(r, rt.route_resolution_km) for r in allowed]
    probes = [[a for a in route_text_areas(f, config, every_km=rt.scenic_probe_every_km) if not a.food]
              for f in frames]
    try:
        results = await run_searches(client, [a for areas in probes for a in areas])
    except PlacesUnavailable:
        return min(allowed, key=lambda r: r.legs[0].duration_min), []
    by_area = {id(area): places for area, places in results}

    def scenery(i: int) -> float:
        seen: dict[str, Place] = {}
        for area in probes[i]:
            for place in by_area.get(id(area), []):
                if frames[i].locate(place.location)[0] <= half_width:
                    seen[place.id] = place
        return sum(_appeal(p) for p in seen.values())

    best = max(range(len(allowed)), key=lambda i: (scenery(i), -allowed[i].legs[0].duration_min))
    return allowed[best], [(a, by_area[id(a)]) for a in probes[best] if id(a) in by_area]


async def choose_route(
    request: GenerateRequest, client: PlacesClient, points: list[LatLng], half_width: float, config: RecommenderConfig,
) -> tuple[Route, list[tuple[SearchArea, list[Place]]]]:
    """The fastest route, or the scenic one leg by leg (with the attraction searches it already ran)."""
    if request.preferences.route_style != "scenic":
        return await client.compute_route(points), []
    legs = await asyncio.gather(*(_scenic_leg(client, a, b, half_width, config) for a, b in zip(points, points[1:])))
    polyline: list[LatLng] = []
    for route, _ in legs:
        polyline += route.polyline[1:] if polyline else route.polyline
    return Route(polyline=polyline, legs=[leg for route, _ in legs for leg in route.legs]), [
        r for _, found in legs for r in found]


def _endpoint_locator(
    stop: ResolvedStop, segment: str, along_km: float, config: RecommenderConfig
) -> Callable[[Place], Optional[Candidate]]:
    """Places inside the starting city or the destination, tagged "start" / "end"."""
    def locate(place: Place) -> Optional[Candidate]:
        if stop.area_bounds is None or not geo.within(stop.area_bounds, place.location):
            return None
        distance = geo.haversine_km(stop.location, place.location)
        return Candidate(place=place, category=config.category_of(place.primary_type, place.types), segment=segment,
                         stop_index=stop.index, distance_from_center_km=round(distance, 3),
                         area_radius_km=round(stop.radius_km, 3), along_route_km=round(along_km, 2))
    return locate


async def road_trip_pool(request: GenerateRequest, client: PlacesClient, config: RecommenderConfig) -> SearchPool:
    rt = config.road_trip
    styles = effective_styles(request, config)
    half_width = detour_km(request, config)

    stops = list(await asyncio.gather(*(resolve_stop(client, s, i, config) for i, s in enumerate(request.stops))))
    order, spots, destination = road_trip_roles(len(stops), request.round_trip)
    route, sampled = await choose_route(request, client, [stops[i].location for i in order], half_width, config)
    frame = RouteFrame.build(route, rt.route_resolution_km)

    bubbles: list[Bubble] = []
    areas: list[SearchArea] = []
    for i in spots:
        stop_bubbles, stop_areas = cover_stop(stops[i], len(bubbles), styles, config)
        bubbles += stop_bubbles
        areas += landmark_areas(stops[i], config) + food_areas(stops[i], config) + stop_areas
    mark_area(stops[0], config)
    areas += landmark_areas(stops[0], config)[:1]  # one thing to do before leaving; meals come from the corridor
    if destination is not None:
        mark_area(stops[destination], config)
        areas += landmark_areas(stops[destination], config) + food_areas(stops[destination], config)
    areas += corridor_areas(frame, half_width, activity_types(styles, config), config.meal_types(),
                            [stops[i] for i in spots], config)
    areas += route_text_areas(frame, config, attractions=not sampled) + lodging_areas(frame, config)
    results = sampled + await run_searches(client, areas)

    total_km = sum(leg.distance_km for leg in route.legs)
    spot_locators = [stop_locator(stops[i], [b for b in bubbles if b.stop_index == i], config) for i in spots]
    endpoint_locators = [_endpoint_locator(stops[0], "start", 0.0, config)]
    if destination is not None:
        endpoint_locators.append(_endpoint_locator(stops[destination], "end", total_km, config))

    def locate(place: Place) -> Optional[Candidate]:
        for at_place in spot_locators + endpoint_locators:  # stopping spots first, then the start and end
            found = at_place(place)
            if found is not None:
                return found
        off, along = frame.locate(place.location)
        if off > half_width:
            return None
        return Candidate(place, config.category_of(place.primary_type, place.types), "route",
                         leg_index=frame.leg_of(along), along_route_km=round(along, 2), detour_km=round(off, 3),
                         area_radius_km=half_width)

    collector = CandidateCollector(locate)
    collector.add_all(results)
    return SearchPool(stops=stops, legs=route.legs, candidates=collector.candidates, bubbles=bubbles,
                      places_requests=client.request_count)
