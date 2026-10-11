"""Destination trip: the whole city covered by a bubble grid, plus landmark searches for its headline sights."""

from __future__ import annotations

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import (
    CandidateCollector,
    cover_stop,
    effective_styles,
    landmark_areas,
    resolve_stop,
    run_searches,
    stop_locator,
)


async def destination_pool(request: GenerateRequest, client: PlacesClient, config: RecommenderConfig) -> SearchPool:
    stop = await resolve_stop(client, request.stops[0], 0, config)
    bubbles, areas = cover_stop(stop, 0, effective_styles(request, config), config)
    # Landmark searches first: they find the sights (and famous restaurants) a city is known for.
    results = await run_searches(client, landmark_areas(stop, config) + areas, config.search.deadline_s,
                                  config.search.landmark_grace_s)

    collector = CandidateCollector(stop_locator(stop, bubbles, config), config, stop.country_code)
    collector.add_all(results)
    return SearchPool(stops=[stop], legs=[], candidates=collector.candidates, bubbles=bubbles,
                      places_requests=client.request_count)
