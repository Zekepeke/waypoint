from __future__ import annotations

from datetime import datetime

from pydantic import Field

from recommendation_system.schemas.common import CamelModel
from recommendation_system.schemas.itinerary import Day, LegOut, StopOut
from recommendation_system.schemas.recommendation import Recommendation


class Counts(CamelModel):
    total: int = 0
    scheduled: int = 0
    suggested: int = 0
    below_threshold: int = 0


class GenerateResponse(CamelModel):
    trip_id: str
    generated_at: datetime
    config_version: str
    reused_search_pool: bool
    places_requests: int
    stops: list[StopOut]
    legs: list[LegOut]
    days: list[Day]
    counts: Counts
    suggestions: list[Recommendation]
    warnings: list[str] = Field(default_factory=list)


class RecommendationList(CamelModel):
    trip_id: str
    generated_at: datetime
    items: list[Recommendation]
