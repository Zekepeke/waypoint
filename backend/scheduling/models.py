"""Data models and schemas for the Two-Tier Itinerary & Routing System.

Defines the structure for:
- Tier 1: MacroStops, MacroRouteWaypoints, and TieredPlanResponse (highway routing)
- Tier 2: MicroDays, MicroActivities, and TieredSuggestions (city-level drilldown)
"""

from __future__ import annotations

from typing import Literal, Optional
from pydantic import Field

from recommendation_system.schemas.common import CamelModel, LatLngOut
from recommendation_system.schemas.itinerary import LegOut


StopClassification = Literal[
    "city_destination",   # Multi-activity city with overnight stay
    "single_location",    # Stop with only one specific attraction
    "pass_through_stop",  # Quick stop along the way (no overnight stay, days == 0)
    "highway_detour",     # Roadside detour sight along the highway
]

WaypointRole = Literal[
    "origin",
    "destination",
    "overnight_city",
    "single_location",
    "pass_through",
    "highway_detour",
]


class MicroActivity(CamelModel):
    """An individual place or activity within a city or along a detour leg (Tier 2)."""

    id: str
    place_id: Optional[str] = None
    name: str
    category: str
    start_time: str
    end_time: str
    is_meal: bool = False
    travel_minutes_from_previous: int = 0
    score: Optional[float] = None
    reasons: list[str] = Field(default_factory=list)
    location: Optional[LatLngOut] = None
    latitude: Optional[float] = None
    longitude: Optional[float] = None
    is_pillar: bool = False
    is_main_routing_location: bool = False


class MicroDay(CamelModel):
    """A single day's scheduled activities within a city or transit leg."""

    date: str
    day_index: int
    kind: str  # "explore" | "transit"
    stop_index: Optional[int] = None
    stop_name: str
    drive_minutes: int = 0
    pillar_name: Optional[str] = None
    pillar_place_id: Optional[str] = None
    activities: list[MicroActivity] = Field(default_factory=list)


class TieredSuggestion(CamelModel):
    """An alternative or swap suggestion for a city or highway corridor."""

    id: str
    place_id: str
    name: str
    location: LatLngOut
    latitude: float
    longitude: float
    address: Optional[str] = None
    formatted_address: Optional[str] = None
    summary: Optional[str] = None
    description: Optional[str] = None
    category: str
    rating: Optional[float] = None
    user_rating_count: int = 0
    user_ratings_total: int = 0
    detour_km: Optional[float] = None
    travel_time: Optional[str] = None
    match_label: Optional[str] = None
    reasons: list[str] = Field(default_factory=list)
    stop_index: Optional[int] = None
    segment: str = "route"


class MacroStop(CamelModel):
    """A primary route stop representing a city, region, or roadside detour (Tier 1)."""

    id: str
    index: int
    name: str
    query: str
    place_id: Optional[str] = None
    stop_type: StopClassification
    is_overnight: bool = True
    days: int = 0
    overnight_town: Optional[str] = None

    # The actual waypoint coordinates to send to Google Routing/Directions for Tier 1:
    location: LatLngOut
    latitude: float
    longitude: float
    formatted_address: Optional[str] = None

    # Routing target information (e.g. city center vs promoted single attraction):
    routing_target_name: str
    routing_target_place_id: Optional[str] = None
    is_promoted_from_activity: bool = False

    # Tier 2 payload (micro places within this stop):
    activities_count: int = 0
    days_schedule: list[MicroDay] = Field(default_factory=list)
    activities: list[MicroActivity] = Field(default_factory=list)
    suggestions: list[TieredSuggestion] = Field(default_factory=list)


class MacroRouteWaypoint(CamelModel):
    """An ordered waypoint for Google Routes API / DirectionsService on the main highway route."""

    stop_id: str
    name: str
    place_id: Optional[str] = None
    location: LatLngOut
    latitude: float
    longitude: float
    waypoint_role: WaypointRole
    leg_index: Optional[int] = None
    notes: Optional[str] = None


class TieredPlanResponse(CamelModel):
    """The unified 2-tiered itinerary response ready for the frontend planning page."""

    trip_id: str
    title: str = "Midwest Road Trip"
    tier1_main_stops: list[MacroStop] = Field(default_factory=list)
    tier1_route_waypoints: list[MacroRouteWaypoint] = Field(default_factory=list)
    tier1_legs: list[LegOut] = Field(default_factory=list)
    unassigned_suggestions: list[TieredSuggestion] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    warnings: list[str] = Field(default_factory=list)
