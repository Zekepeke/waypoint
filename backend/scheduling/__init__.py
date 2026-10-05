"""Two-Tier Itinerary Scheduling & Routing Package for Waypoint.

Exports:
- Data models from scheduling.models
- Plan building and promotion logic from scheduling.builder
- Frontend integration adapters from scheduling.adapters
"""

from scheduling.adapters import (
    to_frontend_macro_trip_locations,
    to_frontend_micro_trip_locations,
)
from scheduling.builder import (
    build_two_tier_plan,
    category_label,
    format_travel_time,
)
from scheduling.models import (
    MacroRouteWaypoint,
    MacroStop,
    MicroActivity,
    MicroDay,
    StopClassification,
    TieredPlanResponse,
    TieredSuggestion,
    WaypointRole,
)
from scheduling.trip_input_adapter import (
    STYLE_UI_TO_ENGINE,
    convert_detour_to_km,
    export_trip_to_recommender_json,
    extract_stops_as_dict_array,
    extract_stops_from_trip_json,
    map_style_to_engine,
    map_styles_list,
    trip_json_to_generate_request,
)

__all__ = [
    # Models
    "MacroRouteWaypoint",
    "MacroStop",
    "MicroActivity",
    "MicroDay",
    "StopClassification",
    "TieredPlanResponse",
    "TieredSuggestion",
    "WaypointRole",
    # Builder
    "build_two_tier_plan",
    "category_label",
    "format_travel_time",
    # Adapters
    "to_frontend_macro_trip_locations",
    "to_frontend_micro_trip_locations",
    # Trip Input Adapter
    "STYLE_UI_TO_ENGINE",
    "convert_detour_to_km",
    "export_trip_to_recommender_json",
    "extract_stops_as_dict_array",
    "extract_stops_from_trip_json",
    "map_style_to_engine",
    "map_styles_list",
    "trip_json_to_generate_request",
]
