from __future__ import annotations

import hashlib
import json

from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import activity_types, effective_styles


def search_fingerprint(request: GenerateRequest, config: RecommenderConfig) -> str:
    """Hash of everything that changes *where* and *how* the trip is searched. Dates, pace and budget are
    deliberately absent: changing them re-plans from the stored pool without new Places calls. So are styles: they
    only pick which place types the activity searches ask for (searched_activity_types), and a stored pool that
    already asked for every type the new styles need is re-planned too (api/service.py)."""
    key = {
        "tripType": request.trip_type,
        "stops": [s.model_dump(by_alias=True) for s in request.stops],
        "roundTrip": request.round_trip,
        "additionalMode": request.additional_mode if len(request.stops) > 1 else None,
        "detourKm": request.preferences.detour_km,  # off the route, or around the destination
        "mustVisitDetourKm": request.preferences.must_visit_detour_km,
        "routeStyle": request.preferences.route_style if request.trip_type == "road_trip" else None,
        # Must-visits are added to the pool during search, so a new list needs a new search.
        "mustVisit": sorted(m.place_id for m in request.must_visit),
        "mustVisitConfig": config.must_visit.model_dump(),
        "searchConfig": config.search.model_dump(),
        "roadTripConfig": config.road_trip.model_dump(),
        "offPathConfig": config.off_path.model_dump(),
        "categories": {k: v.types for k, v in config.categories.items()},
        "mealCategories": config.meals.categories,
    }
    return hashlib.sha1(json.dumps(key, sort_keys=True, default=str).encode()).hexdigest()


def searched_activity_types(request: GenerateRequest, config: RecommenderConfig) -> list[str]:
    """The place types this request's activity searches ask for (its styles' types)."""
    excluded = list(set(request.excluded_styles) | set(request.preferences.excluded_styles))
    return activity_types(effective_styles(request, config), config, excluded)
