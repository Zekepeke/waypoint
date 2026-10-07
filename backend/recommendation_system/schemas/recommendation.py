"""One scored place: stored at trips/{tripId}/recommendations/{placeId} and returned as-is."""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Optional

from pydantic import Field

from recommendation_system.schemas.common import CamelModel, LatLngOut, RecommendationStatus


class Recommendation(CamelModel):
    """Scheduled and unscheduled places share this exact shape, so later features
    (suggestion panel, swaps, search) can show any of them the same way."""

    place_id: str
    name: str
    location: LatLngOut
    address: Optional[str] = None
    types: list[str] = Field(default_factory=list)
    primary_type: Optional[str] = None
    category: str
    rating: Optional[float] = None
    user_rating_count: int = 0
    price_level: Optional[int] = None
    website: Optional[str] = None
    summary: Optional[str] = None
    business_status: Optional[str] = None
    opening_periods: Optional[list[dict[str, Any]]] = None
    score: float
    score_breakdown: dict[str, float]
    reasons: list[str]
    status: RecommendationStatus
    rank: int
    segment: str
    stop_index: Optional[int] = None
    leg_index: Optional[int] = None
    along_route_km: Optional[float] = None
    detour_km: Optional[float] = None
    distance_from_center_km: Optional[float] = None
    area_radius_km: Optional[float] = None
    bubble_index: Optional[int] = None  # which search bubble found it (destination / stop areas)
    landmark: bool = False  # one of the place's headline sights (found by a "top attractions" search)
    local_pick: bool = False  # found by a "best local food" search
    scheduled_date: Optional[date] = None
    seen: bool = False
    fetched_at: datetime
    image_url: Optional[str] = None
