"""Destination trip: the whole city (plus as far around it as the traveler will go, preferences.detourKm) covered
by a bubble grid, plus landmark searches for its headline sights."""

from __future__ import annotations

import asyncio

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
    run_searches,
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
    for i, stop in enumerate(stops):
        stop_bubbles, stop_areas = cover_stop(
            stop, len(bubbles), styles, config, buffer_km=surroundings, excluded_styles=excluded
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
    results = await run_searches(client, areas, config.search.deadline_s, config.search.landmark_grace_s)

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

    # Inter-location flight legs
    legs: list[RouteLeg] = []
    for i in range(len(stops) - 1):
        dist_km = round(geo.haversine_km(stops[i].location, stops[i + 1].location), 1)
        dur_min = round(dist_km / 800.0 * 60.0, 1)  # flight estimate (~800 km/h)
        legs.append(RouteLeg(distance_km=dist_km, duration_min=dur_min))

    return SearchPool(
        stops=stops, legs=legs, candidates=collector.candidates, bubbles=bubbles,
        places_requests=client.request_count, warnings=warnings, must_visit_skips=skips, must_visit_ids=planned_ids,
    )
