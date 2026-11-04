"""Road trip: the drive is the trip. A corridor follows the whole route, and that's where stops come from.

- Corridor: circles along the route, spaced so together they cover a continuous band detour_km either
  side of the road. Each gets one activity and one meal search, so roadside sights and places to eat
  are found the whole way, not just in the cities.
- Stopping spots (the stops the traveler listed between start and end): a full bubble grid with landmark
  searches, like a destination trip; they're the only places that get city-style planning.
- Along the chosen route, every route_query_every_km: a landmark search (notable places from Wikipedia),
  so roadside icons and famous diners get the same "top sight" / "local pick" credit city places get;
  and a hotel search every lodging_every_km, used to end driving days in towns.
- Start: one landmark search (its meals come from the corridor circle there). End: its landmark
  searches, for a little to do on arrival. The traveler usually knows these places.
- Route: the fastest, or with preferences.routeStyle = scenic, the leg alternatives with the most to see
  (sampled with landmark searches) that are at most scenic_max_extra_time slower.

Each place found is tagged with where it sits: inside a stopping spot ("stop:<i>"), in the starting
city ("start"), in the destination ("end"), or along the road ("route", with its km from the start).
"""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Callable, Optional

from app.errors import PlacesUnavailable
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import (
    Bubble, Candidate, LatLng, Place, ResolvedStop, Route, RouteLeg, SearchArea, SearchPool
)
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import (
    CandidateCollector,
    cover_stop,
    effective_styles,
    landmark_areas,
    mark_area,
    must_visit_range_km,
    off_path_km,
    resolve_stop,
    road_trip_roles,
    run_searches,
    stop_locator,
)
from recommendation_system.search.must_visit import (
    add_must_visits,
    fits_route,
    load_must_visits_leniently,
    split_on_trip,
    trip_area_from,
)
from recommendation_system.search.route_frame import RouteFrame

logger = logging.getLogger(__name__)


def corridor_areas(frame: RouteFrame, half_width_km: float, meals: list[str],
                   skip: list[ResolvedStop], config: RecommenderConfig) -> list[SearchArea]:
    """Circles every 2 * half_width km along the route with radius half_width * sqrt(2): neighbors overlap
    just enough to cover a continuous band half_width either side of the road. A long route would need too
    many, so at most road_trip.max_corridor_circles, spaced further apart and wider: the band stays
    continuous, but each circle's result cap now covers more road. Circles centered inside a stopping spot
    are skipped; its bubble grid already covers it.

    They only look for places to eat. A stop on a driving day must score road_trip.min_stop_score, which
    only notable places reach, and those come from the landmark searches along the route; an activity
    search here returned hundreds of places and never a usable stop, so it was dropped to save time."""
    spacing = max(2 * half_width_km, frame.cum[-1] / max(1, config.road_trip.max_corridor_circles - 1))
    radius = min(spacing / math.sqrt(2), config.search.max_radius_km)
    points = [(frame.line[0], 0.0)] + geo.sample_along(frame.line, spacing)
    if frame.cum[-1] - points[-1][1] > spacing / 2:
        points.append((frame.line[-1], frame.cum[-1]))
    areas: list[SearchArea] = []
    for point, km in points:
        if any(s.area_bounds and geo.within(s.area_bounds, point) for s in skip):
            continue
        label = f"route km {km * frame.road_per_line_km:.0f}"
        areas.append(SearchArea(point, radius, meals, "route", f"{label} meals"))
    return areas


def _spaced_points(frame: RouteFrame, every_km: float) -> list[tuple[LatLng, float]]:
    """Points every every_km along the route, starting half an interval in (so not in the starting city)."""
    return geo.sample_along(frame.line, every_km / 2)[::2] or [(frame.line[len(frame.line) // 2], frame.cum[-1] / 2)]


def route_landmark_areas(frame: RouteFrame, config: RecommenderConfig,
                         every_km: Optional[float] = None) -> list[SearchArea]:
    """Landmark searches spaced along the route: famous roadside sights (flagged as top sights) and famous
    restaurants (local picks)."""
    rt = config.road_trip
    radius = config.search.landmark_radius_km
    every = max(every_km or rt.route_query_every_km, frame.cum[-1] / max(1, rt.max_route_landmark_searches))
    return [SearchArea(point, radius, [], "route", f"route km {km * frame.road_per_line_km:.0f} landmarks",
                       landmarks=True)
            for point, km in _spaced_points(frame, every)]


def lodging_areas(frame: RouteFrame, config: RecommenderConfig) -> list[SearchArea]:
    """Hotel searches along the route, so driving days can end in towns with somewhere to stay."""
    rt = config.road_trip
    every = max(rt.lodging_every_km, frame.cum[-1] / max(1, rt.max_lodging_searches))
    radius = every / 2 + 10  # wide enough that neighboring searches meet, however far apart the budget puts them
    return [SearchArea(point, radius, rt.lodging_types, "route", f"route km {km * frame.road_per_line_km:.0f} lodging")
            for point, km in _spaced_points(frame, every)]


def _appeal(place: Place) -> float:
    """How much a sight adds to a drive: how famous it is (its Wikipedia article's size, log scale)."""
    return math.log1p(place.notability)


async def _scenic_leg(
    client: PlacesClient, origin: LatLng, destination: LatLng, half_width: float, config: RecommenderConfig,
) -> tuple[Route, list[tuple[SearchArea, list[Place]]]]:
    """The leg route with the most to see along it, among the router's alternatives and an avoid-highways route,
    if at most scenic_max_extra_time slower than the fastest. Returns it with its sampled attractions."""
    rt = config.road_trip
    options = await client.compute_leg_routes(origin, destination, alternatives=True)
    try:
        options += await client.compute_leg_routes(origin, destination, avoid_highways=True)
    except PlacesUnavailable:
        logger.warning("Avoid-highways route unavailable; comparing the router's alternatives only")
    if not options:
        raise PlacesUnavailable()
    fastest = min(r.legs[0].duration_min for r in options)
    allowed = [r for r in options if r.legs[0].duration_min <= fastest * (1 + rt.scenic_max_extra_time)]
    frames = [RouteFrame.build(r, rt.route_resolution_km) for r in allowed]
    probes = [route_landmark_areas(f, config, every_km=rt.scenic_probe_every_km) for f in frames]
    try:
        results = await run_searches(client, [a for areas in probes for a in areas], config.search.deadline_s,
                                     config.search.landmark_grace_s)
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


async def find_return_anchor_stop(
    origin: ResolvedStop,
    destination: ResolvedStop,
    client: PlacesClient,
    config: RecommenderConfig,
    index: int,
    max_multiplier: float = 1.5,
) -> Optional[ResolvedStop]:
    """Find a distinct anchor location for the return journey of a round trip.

    Ensures:
    1. It sits off the direct route between origin and destination to form an alternate path.
    2. Total return distance (destination -> anchor -> origin) does not exceed
       max_multiplier (150%) of direct distance.
    3. Searches for notable places/settlements to anchor activities and dining.
    """
    direct_dist = geo.haversine_km(destination.location, origin.location)
    if direct_dist < 10.0:
        return None

    # Midpoint between destination and origin
    mid_lat = (destination.location.lat + origin.location.lat) / 2.0
    mid_lng = (destination.location.lng + origin.location.lng) / 2.0

    target_offset_km = min(100.0, max(35.0, 0.22 * direct_dist))
    target_offset_km = min(target_offset_km, 0.50 * direct_dist)

    alt_anchor_loc: Optional[LatLng] = None
    try:
        alt_routes = await client.compute_leg_routes(destination.location, origin.location, alternatives=True)
        if len(alt_routes) > 1 and len(alt_routes[1].polyline) > 2:
            alt_poly = alt_routes[1].polyline
            mid_pt = alt_poly[len(alt_poly) // 2]
            test_dist = geo.haversine_km(destination.location, mid_pt) + geo.haversine_km(mid_pt, origin.location)
            if test_dist <= max_multiplier * direct_dist:
                alt_anchor_loc = mid_pt
    except Exception as exc:
        logger.debug("Alternate leg route lookup for anchor: %r", exc)

    if alt_anchor_loc is None:
        alt_anchor_loc = geo.offset_km(LatLng(mid_lat, mid_lng), target_offset_km, target_offset_km)

    anchor_name = f"Scenic Anchor near {origin.name}"
    anchor_place_id = f"anchor_{index}"
    anchor_coords = alt_anchor_loc

    try:
        nearby_sights = await client.search_landmarks(alt_anchor_loc, radius_km=min(50.0, target_offset_km * 1.2))
        if nearby_sights:
            best_sight = nearby_sights[0]
            anchor_name = best_sight.town or best_sight.name
            anchor_coords = best_sight.location
            anchor_place_id = best_sight.id
    except Exception as exc:
        logger.debug("Landmark search for anchor: %r", exc)

    final_return_dist = geo.haversine_km(destination.location, anchor_coords) + geo.haversine_km(anchor_coords, origin.location)
    if final_return_dist > max_multiplier * direct_dist:
        anchor_coords = LatLng(
            (alt_anchor_loc.lat + mid_lat) / 2.0,
            (alt_anchor_loc.lng + mid_lng) / 2.0,
        )

    anchor_stop = ResolvedStop(
        index=index,
        query=anchor_name,
        name=anchor_name,
        location=anchor_coords,
        radius_km=config.search.default_span_km / 2.0,
        place_id=anchor_place_id,
        country_code=origin.country_code,
    )
    mark_area(anchor_stop, config)
    return anchor_stop


def build_round_trip_loop_order(stops: list[ResolvedStop]) -> tuple[list[int], list[int], Optional[int]]:
    """Builds a round-trip loop using user-specified additional stops for outbound and return legs.

    If stops >= 4 (start, >= 2 intermediate stops, destination), partitions the intermediate
    stops into outbound and return journeys to create a loop rather than retracing the same path.
    """
    n = len(stops)
    if n < 4:
        order = list(range(n)) + [0]
        spots = list(range(1, n))
        return order, spots, None

    origin_loc = stops[0].location
    dest_idx = max(range(1, n), key=lambda i: geo.haversine_km(origin_loc, stops[i].location))

    intermediate_indices = [i for i in range(1, n) if i != dest_idx]
    if len(intermediate_indices) < 2:
        order = list(range(n)) + [0]
        spots = list(range(1, n))
        return order, spots, None

    half = len(intermediate_indices) // 2
    outbound_intermediates = intermediate_indices[:half]
    return_intermediates = intermediate_indices[half:]

    loop_order = [0] + outbound_intermediates + [dest_idx] + return_intermediates + [0]

    direct_order = list(range(n)) + [0]
    direct_dist = sum(
        geo.haversine_km(stops[direct_order[i]].location, stops[direct_order[i + 1]].location)
        for i in range(len(direct_order) - 1)
    )
    loop_dist = sum(
        geo.haversine_km(stops[loop_order[i]].location, stops[loop_order[i + 1]].location)
        for i in range(len(loop_order) - 1)
    )

    if direct_dist > 0 and loop_dist <= 1.5 * direct_dist:
        spots_list = outbound_intermediates + [dest_idx] + return_intermediates
        return loop_order, spots_list, None

    order = list(range(n)) + [0]
    spots = list(range(1, n))
    return order, spots, None


async def choose_route(
    request: GenerateRequest, client: PlacesClient, points: list[LatLng], half_width: float, config: RecommenderConfig,
) -> tuple[Route, list[tuple[SearchArea, list[Place]]]]:
    """The fastest route, or the scenic one leg by leg (with the landmark searches it already ran)."""
    if request.preferences.route_style != "scenic":
        if request.round_trip and len(points) >= 3:
            try:
                outbound_points = points[:-1]
                return_origin = points[-2]
                return_dest = points[-1]
                alt_return_routes = await client.compute_leg_routes(return_origin, return_dest, alternatives=True)
                direct_outbound = await client.compute_route(outbound_points) if len(outbound_points) >= 2 else None
                if direct_outbound is not None and len(alt_return_routes) > 1:
                    chosen_return = alt_return_routes[1]
                    primary_return = alt_return_routes[0]
                    p_dist = sum(l.distance_km for l in primary_return.legs)
                    c_dist = sum(l.distance_km for l in chosen_return.legs)
                    if p_dist > 0 and c_dist <= 1.5 * p_dist:
                        comb_poly = list(direct_outbound.polyline) + list(chosen_return.polyline[1:])
                        comb_legs = list(direct_outbound.legs) + list(chosen_return.legs)
                        return Route(polyline=comb_poly, legs=comb_legs), []
            except Exception as exc:
                logger.debug("Alternate return route fallback: %r", exc)

        return await client.compute_route(points), []
    legs = await asyncio.gather(*(_scenic_leg(client, a, b, half_width, config) for a, b in zip(points, points[1:])))
    polyline: list[LatLng] = []
    for route, _ in legs:
        polyline += route.polyline[1:] if polyline else route.polyline
    return Route(polyline=polyline, legs=[leg for route, _ in legs for leg in route.legs]), [
        r for _, found in legs for r in found]


def _endpoint_locator(
    stop: ResolvedStop, segment: str, along_km: float, config: RecommenderConfig,
    bubbles: Optional[list[Bubble]] = None,
) -> Callable[[Place], Optional[Candidate]]:
    """Places inside the starting city or the destination, tagged "start" / "end"."""
    from recommendation_system.search.common import nearest_bubble

    def locate(place: Place) -> Optional[Candidate]:
        if stop.area_bounds is None or not geo.within(stop.area_bounds, place.location):
            return None
        distance = geo.haversine_km(stop.location, place.location)
        b_idx = nearest_bubble(place, bubbles) if bubbles else None
        return Candidate(place=place, category=config.category_of(place.primary_type, place.types), segment=segment,
                         stop_index=stop.index, distance_from_center_km=round(distance, 3),
                         area_radius_km=round(stop.radius_km, 3), along_route_km=round(along_km, 2),
                         bubble_index=b_idx)
    return locate


async def road_trip_pool(request: GenerateRequest, client: PlacesClient, config: RecommenderConfig) -> SearchPool:
    rt = config.road_trip
    styles = effective_styles(request, config)
    half_width = off_path_km("road_trip", request.preferences.detour_km, config)
    warnings: list[str] = []

    resolved, (must_visit, skips) = await asyncio.gather(
        asyncio.gather(*(resolve_stop(client, s, i, config) for i, s in enumerate(request.stops))),
        load_must_visits_leniently(request.must_visit, client, config, warnings),
    )
    stops = list(resolved)
    for stop in stops:
        mark_area(stop, config)  # bounds first, to check must-visits (cover_stop sets the same ones again)

    if request.round_trip:
        if len(stops) == 2:
            anchor_stop = await find_return_anchor_stop(
                origin=stops[0],
                destination=stops[1],
                client=client,
                config=config,
                index=len(stops),
                max_multiplier=1.5,
            )
            if anchor_stop is not None:
                stops.append(anchor_stop)

        if len(stops) >= 4:
            order, spots, destination = build_round_trip_loop_order(stops)
        else:
            order, spots, destination = road_trip_roles(len(stops), request.round_trip)
    else:
        order, spots, destination = road_trip_roles(len(stops), request.round_trip)

    points = [stops[i].location for i in order]
    route, sampled = await choose_route(request, client, points, half_width, config)
    frame = RouteFrame.build(route, rt.route_resolution_km)
    # Must-visits picked when the traveler would go further off the road stay on the trip after they narrow it.
    must_visit_range = must_visit_range_km(request, config)
    area = trip_area_from("road_trip", stops, request.round_trip, frame, must_visit_range, config)
    if request.preferences.route_style == "scenic" and not fits_route([p for _, p in must_visit], area, config):
        # Must-visits were checked against the fastest route when they were picked; keep them on the trip.
        warnings.append("The scenic route would leave out some of your must-visit places, so this trip takes the "
                        "fastest route instead.")
        route, sampled = await client.compute_route(points), []
        frame = RouteFrame.build(route, rt.route_resolution_km)
        area = trip_area_from("road_trip", stops, request.round_trip, frame, must_visit_range, config)
    # One outside the trip is left out (reported as unscheduled), not a reason to fail the others' plan.
    must_visit, outside = split_on_trip(must_visit, area, config)
    skips = skips + outside

    bubbles: list[Bubble] = []
    areas: list[SearchArea] = []
    excluded = list(set(request.excluded_styles) | set(request.preferences.excluded_styles))
    for i in spots:
        stop_bubbles, stop_areas = cover_stop(stops[i], len(bubbles), styles, config, excluded_styles=excluded)
        bubbles += stop_bubbles
        areas += landmark_areas(stops[i], config) + stop_areas
    areas += landmark_areas(stops[0], config, center_only=True)  # one thing to do before leaving; meals come from the corridor
    if destination is not None:
        dest_bubbles, dest_areas = cover_stop(stops[destination], len(bubbles), styles, config, excluded_styles=excluded)
        bubbles += dest_bubbles
        areas += landmark_areas(stops[destination], config) + dest_areas
    areas += corridor_areas(frame, half_width, config.meal_types(), [stops[i] for i in spots], config)
    areas += (route_landmark_areas(frame, config) if not sampled else []) + lodging_areas(frame, config)
    results = sampled + await run_searches(client, areas, config.search.deadline_s, config.search.landmark_grace_s)

    total_km = sum(leg.distance_km for leg in route.legs)
    spot_locators = [stop_locator(stops[i], [b for b in bubbles if b.stop_index == i], config) for i in spots]
    endpoint_locators = [_endpoint_locator(stops[0], "start", 0.0, config)]
    if destination is not None:
        dest_bubbles_list = [b for b in bubbles if b.stop_index == destination]
        endpoint_locators.append(_endpoint_locator(stops[destination], "end", total_km, config, bubbles=dest_bubbles_list))

    def locate_within(width_km: float) -> Callable[[Place], Optional[Candidate]]:
        """Where a place sits on the trip, if it's in a stop or at most width_km off the route."""
        def locate(place: Place) -> Optional[Candidate]:
            for at_place in spot_locators + endpoint_locators:  # stopping spots first, then the start and end
                found = at_place(place)
                if found is not None:
                    return found
            off, along = frame.locate(place.location)
            if off > width_km:
                return None
            return Candidate(place, config.category_of(place.primary_type, place.types), "route",
                             leg_index=frame.leg_of(along), along_route_km=round(along, 2), detour_km=round(off, 3),
                             area_radius_km=width_km)
        return locate

    collector = CandidateCollector(locate_within(half_width), config, stops[0].country_code)
    collector.add_all(results)
    # Must-visits may sit further off the road than suggestions (must_visit.road_trip_off_route).
    planned_ids: dict[str, str] = {}
    skips += add_must_visits(collector, must_visit, locate_within(area.allowance_km), planned_ids)
    return SearchPool(
        stops=stops, legs=route.legs, candidates=collector.candidates, bubbles=bubbles,
        places_requests=client.request_count, warnings=warnings,
        order=order, spots=spots, destination=destination, must_visit_skips=skips, must_visit_ids=planned_ids,
    )
