"""API request/response bodies and the shapes stored in Firestore (camelCase on the wire)."""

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
from recommendation_system.schemas.itinerary import (
    Activity,
    Day,
    LegOut,
    LocationOptionOut,
    LocationOptions,
    SectionOut,
    StopOut,
)
from recommendation_system.schemas.recommendation import Recommendation
from recommendation_system.schemas.request import GenerateRequest, StopInput, TripPreferences
from recommendation_system.schemas.responses import Counts, GenerateResponse, RecommendationList, TripPlanResponse

__all__ = [
    "Activity",
    "CamelModel",
    "Counts",
    "Day",
    "DayKind",
    "GenerateRequest",
    "GenerateResponse",
    "LatLngOut",
    "LegOut",
    "LocationOptionOut",
    "LocationOptions",
    "Pace",
    "PlaceId",
    "Recommendation",
    "RecommendationList",
    "RecommendationStatus",
    "SectionOut",
    "StopInput",
    "StopOut",
    "TripId",
    "TripPlanResponse",
    "TripPreferences",
    "TripType",
]
