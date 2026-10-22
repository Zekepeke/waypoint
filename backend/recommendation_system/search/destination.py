"""Destination trip: the whole city (plus as far around it as the traveler will go, preferences.detourKm) covered
by a bubble grid, plus landmark searches for its headline sights."""

from __future__ import annotations

import asyncio

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import SearchPool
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
    check_on_trip,
    load_must_visits,
    trip_area_from,
)


async def destination_pool(request: GenerateRequest, client: PlacesClient, config: RecommenderConfig) -> SearchPool:
    warnings: list[str] = []
    stop, must_visit = await asyncio.gather(resolve_stop(client, request.stops[0], 0, config),
                                            load_must_visits(request.must_visit, client, config, warnings))
    surroundings = off_path_km("destination", request.preferences.detour_km, config)
    excluded = list(set(request.excluded_styles) | set(request.preferences.excluded_styles))
    bubbles, areas = cover_stop(stop, 0, effective_styles(request, config), config, buffer_km=surroundings, excluded_styles=excluded)
    area = trip_area_from("destination", [stop], False, None, request.preferences.detour_km, config)
    # Must-visits picked when the traveler would go further out stay on the trip after they narrow it.
    area.buffer_km += must_visit_range_km(request, config) - surroundings
    check_on_trip(must_visit, area, config)  # before the searches, so a place outside the trip fails fast
    # Landmark searches first: they find the sights (and famous restaurants) a city is known for.
    results = await run_searches(client, landmark_areas(stop, config) + areas, config.search.deadline_s,
                                  config.search.landmark_grace_s)

    collector = CandidateCollector(stop_locator(stop, bubbles, config), config, stop.country_code)
    collector.add_all(results)
    # Must-visits may sit a little past the destination's bounds (must_visit.destination_buffer).
    add_must_visits(collector, must_visit, area, stop_locator(stop, bubbles, config, area.must_visit_bounds(stop)), config)
    return SearchPool(stops=[stop], legs=[], candidates=collector.candidates, bubbles=bubbles,
                      places_requests=client.request_count, warnings=warnings)
