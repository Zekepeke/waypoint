"""Where the trip goes: resolved stops, the driving route, and the areas searched."""

from __future__ import annotations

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
    """A picked stop with its real location and bounds, loaded from Google by place ID."""

    index: int
    query: str  # the name the user picked; used in "top attractions in <query>"
    name: str
    place_id: Optional[str]
    location: LatLng
    radius_km: float  # half-diagonal of the area searched around this stop
    viewport: Optional[tuple[LatLng, LatLng]] = None  # (southwest, northeast) bounds from Google
    bubble_count: int = 0
    types: list[str] = field(default_factory=list)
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
    text_query: Optional[str] = None  # set = Text Search instead of Nearby Search
    food: bool = False  # a search.food_queries text search: its results are local picks


@dataclass
class SearchPool:
    """Everything the search step produced. Re-planning from a stored pool skips search entirely."""

    stops: list[ResolvedStop]
    legs: list[RouteLeg]
    candidates: list[Candidate]
    bubbles: list[Bubble] = field(default_factory=list)
    places_requests: int = 0
    warnings: list[str] = field(default_factory=list)
