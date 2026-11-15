"""Destination trip: the whole city (plus as far around it as the traveler will go, preferences.detourKm) covered
by a bubble grid, plus landmark searches for its headline sights."""

from __future__ import annotations

import asyncio
from typing import Optional

from app.errors import RouteNotDrivable
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, Candidate, Place, RouteLeg, SearchArea, SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import (
    CandidateCollector,
    cover_stop,
    effective_styles,
    landmark_areas,
    must_visit_range_km,
    off_path_km,
    resolve_stop,
    paced_deadline,
    run_searches,
    stop_bubble_budget,
    within_search_budget,
    stop_locator,
)
from recommendation_system.search.must_visit import (
    add_must_visits,
    load_must_visits_leniently,
    split_on_trip,
    trip_area_from,
)


async def destination_pool(request: GenerateRequest, client: PlacesClient, config: RecommenderConfig) -> SearchPool:
    warnings: list[str] = []
    resolved_stops, (must_visit, skips) = await asyncio.gather(
        asyncio.gather(*(resolve_stop(client, s, i, config) for i, s in enumerate(request.stops))),
        load_must_visits_leniently(request.must_visit, client, config, warnings),
    )
    stops = list(resolved_stops)
    surroundings = off_path_km("destination", request.preferences.detour_km, config)
    excluded = list(set(request.excluded_styles) | set(request.preferences.excluded_styles))
    styles = effective_styles(request, config)

    bubbles: list[Bubble] = []
    areas: list[SearchArea] = []
    per_stop = stop_bubble_budget(len(stops), config)  # many destinations: each searched more lightly
    for i, stop in enumerate(stops):
        stop_bubbles, stop_areas = cover_stop(
            stop, len(bubbles), styles, config, buffer_km=surroundings, excluded_styles=excluded,
            max_bubbles=per_stop,
        )
        bubbles += stop_bubbles
        areas += landmark_areas(stop, config) + stop_areas

    area = trip_area_from("destination", stops, False, None, request.preferences.detour_km, config)
    # Must-visits picked when the traveler would go further out stay on the trip after they narrow it.
    area.buffer_km += must_visit_range_km(request, config) - surroundings
    # One outside the trip is left out (reported as unscheduled), not a reason to fail the others' plan.
    must_visit, outside = split_on_trip(must_visit, area, config)
    skips = skips + outside
    # Landmark searches first: they find the sights (and famous restaurants) a city is known for.
    areas = within_search_budget(areas, config)
    results = await run_searches(client, areas, paced_deadline(areas, config.search.deadline_s, config),
                                 config.search.landmark_grace_s)

    # Locators for candidates
    stop_locators = [
        stop_locator(stop, [b for b in bubbles if b.stop_index == i], config)
        for i, stop in enumerate(stops)
    ]

    def locate(place: Place) -> Optional[Candidate]:
        for at_stop in stop_locators:
            found = at_stop(place)
            if found is not None:
                return found
        return None

    collector = CandidateCollector(locate, config, stops[0].country_code)
    collector.add_all(results)

    mv_locators = [
        stop_locator(stop, [b for b in bubbles if b.stop_index == i], config, area.must_visit_bounds(stop))
        for i, stop in enumerate(stops)
    ]

    def locate_mv(place: Place) -> Optional[Candidate]:
        for at_stop in mv_locators:
            found = at_stop(place)
            if found is not None:
                return found
        return None

    # Must-visits may sit a little past the destination's bounds (must_visit.destination_buffer).
    planned_ids: dict[str, str] = {}
    skips += add_must_visits(collector, must_visit, locate_mv, planned_ids)

    # With extra destinations the main one (stops[0]) is the hub: each extra is a side trip from it and back, so the
    # legs are the loop hub -> extra 1 -> ... -> extra n -> hub. By air (a ~800 km/h estimate, the default), or by road
    # when no flight was found for one of them (the router's real drive times).
    legs: list[RouteLeg] = []
    if len(stops) > 1:
        loop = [stops[i].location for i in [*range(len(stops)), 0]]
        if request.additional_mode == "road":
            try:
                legs = list((await client.compute_route(loop)).legs)
            except Exception as exc:
                raise RouteNotDrivable("No flights and no drivable road between these destinations.") from exc
        else:
            for a, b in zip(loop, loop[1:]):
                dist_km = round(geo.haversine_km(a, b), 1)
                legs.append(RouteLeg(distance_km=dist_km, duration_min=round(dist_km / 800.0 * 60.0, 1)))

    return SearchPool(
        stops=stops, legs=legs, candidates=collector.candidates, bubbles=bubbles,
        places_requests=client.request_count, warnings=warnings, must_visit_skips=skips, must_visit_ids=planned_ids,
    )
