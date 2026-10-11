"""A place found for a trip, before and after scoring."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Optional

from recommendation_system.domain.place import Place


@dataclass
class Candidate:
    """A place plus where it sits relative to the trip."""

    place: Place
    category: str
    segment: str  # "stop:<i>"; on road trips also "route" (along the drive), "start" or "end"
    stop_index: Optional[int] = None
    leg_index: Optional[int] = None
    distance_from_center_km: Optional[float] = None
    area_radius_km: Optional[float] = None
    along_route_km: Optional[float] = None  # km from the start of its leg
    detour_km: Optional[float] = None  # straight-line distance from the route
    bubble_index: Optional[int] = None  # the search bubble it belongs to (stop segments only)
    landmark: bool = False  # returned by a "top attractions in <place>" search
    local_pick: bool = False  # returned by a "best local food in <place>" search
    must_visit: bool = False  # on the traveler's must-visit list: always eligible, always scheduled


@dataclass
class ScoredCandidate:
    candidate: Candidate
    score: float
    breakdown: dict[str, float]
    reasons: list[str]
    status: str = "below_threshold"  # scheduled | suggested | below_threshold
    rank: int = 0
    scheduled_date: Optional[str] = None

    @property
    def place(self) -> Place:
        return self.candidate.place

    @property
    def category(self) -> str:
        return self.candidate.category
