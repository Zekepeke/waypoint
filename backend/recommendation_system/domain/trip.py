"""Where the trip goes: resolved stops, the driving route, and the areas searched."""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional

from recommendation_system.domain.candidate import Candidate
from recommendation_system.domain.place import LatLng


@dataclass
class LocationOption:
    """A verified place (city, region, park...) the user can pick as a stop."""

    place_id: str
    name: str  # "Barcelona"
    description: str  # "Barcelona, Spain"
    types: list[str] = field(default_factory=list)


@dataclass
class ResolvedStop:
    """A picked stop with its real location and bounds, loaded by place ID (Geoapify place details)."""

    index: int
    query: str  # the name the user picked
    name: str
    place_id: Optional[str]
    location: LatLng
    radius_km: float  # half-diagonal of the area searched around this stop
    viewport: Optional[tuple[LatLng, LatLng]] = None  # (southwest, northeast) bounds of the place
    bubble_count: int = 0
    types: list[str] = field(default_factory=list)
    country_code: Optional[str] = None
    # The rectangle actually covered: the place's own bounds (viewport, or a default span around it),
    # widened by any buffer. Places outside it are dropped, even if a bubble at the edge found them.
    area_bounds: Optional[tuple[LatLng, LatLng]] = None


@dataclass
class RouteLeg:
    distance_km: float
    duration_min: float


@dataclass
class Route:
    polyline: list[LatLng]
    legs: list[RouteLeg]


def driving_days(minutes: float, max_minutes: float, overrun_min: float = 0.0) -> int:
    """Days to drive `minutes` at most `max_minutes` a day. A drive only a little over (by up to `overrun_min` in
    all) is one longer day, not a full day and a stub the next: 6.4 hours with a 6-hour day is one day, not 5h40 and
    then 45 minutes. With n days the average is still at most max_minutes + overrun_min / n."""
    if max_minutes <= 0:
        return 1
    return max(1, math.ceil((minutes - max(0.0, overrun_min)) / max_minutes - 1e-9))


@dataclass
class Bubble:
    """One circle of the grid laid over a destination or stop. Nearby bubbles become one day."""

    index: int  # unique across the whole trip
    stop_index: int
    center: LatLng
    radius_km: float


@dataclass
class SearchArea:
    center: LatLng
    radius_km: float
    included_types: list[str]
    segment: str  # "stop:<i>" or "corridor"
    label: str
    bubble_index: Optional[int] = None
    landmarks: bool = False  # a landmark search (notable places from Wikipedia) instead of a category search


@dataclass
class MustVisitSkip:
    """A must-visit the search could not use: why, and the sentence that explains it (the wording the route that
    checks a must-visit when it is picked uses). Planning reports it as unscheduled instead of failing the trip."""

    place_id: str
    name: str
    code: str  # "not_found" | "is_area" | "outside_trip"
    message: str


@dataclass
class SearchPool:
    """Everything the search step produced. Re-planning from a stored pool skips search entirely."""

    stops: list[ResolvedStop]
    legs: list[RouteLeg]
    candidates: list[Candidate]
    bubbles: list[Bubble] = field(default_factory=list)
    places_requests: int = 0
    warnings: list[str] = field(default_factory=list)
    order: Optional[list[int]] = None
    spots: Optional[list[int]] = None
    destination: Optional[int] = None
    must_visit_skips: list[MustVisitSkip] = field(default_factory=list)  # must-visits the search had to leave out
    # The id a must-visit was picked by -> the id of the place planned for it (a place search also found under a
    # Wikidata id is planned under that one).
    must_visit_ids: dict[str, str] = field(default_factory=dict)
    user_stops: Optional[int] = None  # road trips: the first this-many stops are the traveler's (or chosen for them)
