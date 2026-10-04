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
]
