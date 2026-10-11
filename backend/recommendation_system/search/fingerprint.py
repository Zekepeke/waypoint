from __future__ import annotations

import hashlib
import json

from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import GenerateRequest
from recommendation_system.search.common import effective_styles


def search_fingerprint(request: GenerateRequest, config: RecommenderConfig) -> str:
    """Hash of everything that changes *what is searched*. Dates and pace are deliberately absent:
    changing them re-plans from the stored pool without new Places calls."""
    key = {
        "tripType": request.trip_type,
        "stops": [s.model_dump(by_alias=True) for s in request.stops],
        "roundTrip": request.round_trip,
        "styles": sorted(effective_styles(request, config)),
        "detourKm": request.preferences.detour_km,  # off the route, or around the destination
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
