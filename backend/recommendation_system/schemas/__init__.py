"""API request/response bodies and the shapes stored in Firestore (camelCase on the wire)."""

from recommendation_system.schemas.budget import BudgetSummary, DayCost, TransportCost
from recommendation_system.schemas.common import (
    CamelModel,
    DayKind,
    LatLngOut,
    Pace,
    PlaceId,
    RecommendationStatus,
    TripId,
    TripType,
)
from recommendation_system.schemas.day_reasons import DayReason, DayReasonCode
from recommendation_system.schemas.itinerary import (
    Activity,
    ActivityWeather,
    Day,
    DayWeather,
    HourlyForecastPoint,
    LegOut,
    LocationOptionOut,
    LocationOptions,
    SectionOut,
    StopOut,
    TransitWeather,
    WaypointWeather,
    WeatherSource,
)
from recommendation_system.schemas.must_visit_result import MustVisitResult
from recommendation_system.schemas.recommendation import Recommendation
from recommendation_system.schemas.request import GenerateRequest, MustVisitInput, StopInput, TripPreferences
from recommendation_system.schemas.responses import Counts, GenerateResponse, RecommendationList, TripPlanResponse

__all__ = [
    "Activity",
    "ActivityWeather",
    "BudgetSummary",
    "DayCost",
    "CamelModel",
    "Counts",
    "Day",
    "DayKind",
    "DayReason",
    "DayReasonCode",
    "DayWeather",
    "WeatherSource",
    "HourlyForecastPoint",
    "GenerateRequest",
    "GenerateResponse",
    "LatLngOut",
    "LegOut",
    "LocationOptionOut",
    "LocationOptions",
    "MustVisitInput",
    "MustVisitResult",
    "Pace",
    "PlaceId",
    "Recommendation",
    "RecommendationList",
    "RecommendationStatus",
    "SectionOut",
    "StopInput",
    "StopOut",
    "TransitWeather",
    "TransportCost",
    "TripId",
    "TripPlanResponse",
    "TripPreferences",
    "TripType",
    "WaypointWeather",
]
