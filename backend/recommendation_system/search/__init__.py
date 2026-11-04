"""Step 1 of the pipeline: turn a trip spec into a pool of candidate places."""

from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import SearchPool
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import effective_styles, off_path_km, road_trip_roles
from recommendation_system.search.destination import destination_pool
from recommendation_system.search.exclusions import (
    ExcludedArea, PlacesToAvoid, in_excluded_area, resolve_excluded_areas)
from recommendation_system.search.fingerprint import search_fingerprint, searched_activity_types
from recommendation_system.search.road_trip import road_trip_pool


async def build_pool(
    request: GenerateRequest, client: PlacesClient, config: RecommenderConfig,
    excluded: Optional[PlacesToAvoid] = None,
) -> SearchPool:
    if request.trip_type == "destination":
        return await destination_pool(request, client, config)
    return await road_trip_pool(request, client, config, excluded)


__all__ = ["ExcludedArea", "PlacesToAvoid", "build_pool", "in_excluded_area", "resolve_excluded_areas", "effective_styles", "off_path_km", "road_trip_roles", "search_fingerprint", "searched_activity_types"]
