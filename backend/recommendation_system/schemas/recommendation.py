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
    rating: Optional[float] = None  # empty: open data has no ratings (kept for a future ratings source)
    user_rating_count: int = 0
    price_level: Optional[int] = None
    fee: Optional[bool] = None  # OSM fee tag: entry charged (True) or free (False)
    charge: Optional[str] = None  # OSM charge tag, as written ("15 EUR")
    # One traveler's cost to visit (or eat here, at the meal it suits best), estimated by budget/pricing.py.
    estimated_cost_usd: Optional[float] = None
    cost_note: Optional[str] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    opening_hours: Optional[str] = None  # OSM opening_hours text
    hours_source: Optional[str] = None  # "tomtom" when the hours came from TomTom (in OSM's format); else OSM
    summary: Optional[str] = None  # what it is, in a line
    # A paragraph on what the place is (Wikipedia's lead, or one built from its OSM data) and where to read
    # more, filled in after planning for the places the traveler sees (places/details.py).
    about: Optional[str] = None
    wikipedia_url: Optional[str] = None
    business_status: Optional[str] = None
    opening_periods: Optional[list[dict[str, Any]]] = None
    wikidata: Optional[str] = None  # "Q48435"
    notability: int = 0  # Wikipedia language editions covering it
    brand: Optional[str] = None  # set on chain branches (OSM brand tag)
    country_code: Optional[str] = None
    town: Optional[str] = None
    includes: list[str] = Field(default_factory=list)  # famous things inside it, part of the visit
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
    landmark: bool = False  # one of the place's headline sights (found by the Wikipedia landmark search)
    local_pick: bool = False  # a meal spot serving the local cuisine, or famous enough for Wikipedia
    must_visit: bool = False  # on the traveler's must-visit list
    scheduled_date: Optional[date] = None
    seen: bool = False
    fetched_at: datetime
    image_url: Optional[str] = None
    # A photo found for the card after planning, stored with the trip (POST /locations/place-photos), and whether
    # one was looked for at all (none found: the card shows a map without asking again).
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    photo_checked: bool = False
