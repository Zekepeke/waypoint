from __future__ import annotations

from datetime import datetime
from typing import Optional

from pydantic import Field

from recommendation_system.schemas.budget import BudgetSummary
from recommendation_system.schemas.common import CamelModel
from recommendation_system.schemas.itinerary import Day, LegOut, StopOut
from recommendation_system.schemas.must_visit_result import MustVisitResult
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
    # What this generation did with each of the trip's must-visit places (replaced by the next generation).
    must_visit_results: list[MustVisitResult] = Field(default_factory=list)
    budget: Optional[BudgetSummary] = None
    # Only when asked for (?includePlan=true): the plan exactly as GET /plan returns it, so the client needn't
    # read it back. Status "enriching" when some weather, photos or details were still coming: GET /plan has them.
    plan: Optional["TripPlanResponse"] = None


class RecommendationList(CamelModel):
    trip_id: str
    generated_at: datetime
    items: list[Recommendation]


class TripPlanResponse(CamelModel):
    trip_id: str
    generated_at: Optional[datetime] = None
    status: str = "not_generated"
    days: list[Day] = Field(default_factory=list)
    legs: list[LegOut] = Field(default_factory=list)
    stops: list[StopOut] = Field(default_factory=list)
    suggestions: list[Recommendation] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)
    # From the last generation; empty for a plan generated before they were kept.
    must_visit_results: list[MustVisitResult] = Field(default_factory=list)
    # Recomputed from the plan as it stands, so the traveler's own edits show in the total.
    budget: Optional[BudgetSummary] = None
    # The trip's version when this was read (set by GET /plan): what the next edit must send as expectedVersion.
    version: int = 0


class PlanSaved(CamelModel):
    """The plan's days after an edit was saved (PUT /trips/{id}/plan/days), and the trip's new version: send it
    with the next edit."""

    days: list[Day]
    version: int


TripPlanResponse.model_rebuild()
GenerateResponse.model_rebuild()

