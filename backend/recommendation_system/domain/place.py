"""A real-world place from open data (OpenStreetMap via Geoapify, Wikipedia/Wikidata), normalized."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

MINUTES_PER_DAY = 24 * 60
MINUTES_PER_WEEK = 7 * MINUTES_PER_DAY


@dataclass(frozen=True)
class LatLng:
    lat: float
    lng: float


@dataclass
class Place:
    id: str
    name: str
    location: LatLng
    types: tuple[str, ...] = ()
    primary_type: Optional[str] = None
    # No open data source publishes ratings or review counts, so these stay empty unless a ratings
    # provider is added; scoring gives them zero weight by default (defaults.yaml).
    rating: Optional[float] = None
    user_rating_count: int = 0
    price_level: Optional[int] = None  # 0 (free) .. 4 (very expensive)
    # Entry, from OSM: fee=yes/no (None when untagged) and charge, the amount as written ("15 EUR"). Read by
    # budget/pricing.py, which estimates every place's cost.
    fee: Optional[bool] = None
    charge: Optional[str] = None
    # Opening hours as periods: [{"open": {day, hour, minute}, "close": {...}}], day 0 = Sunday,
    # parsed from OSM's opening_hours tag (places/opening_hours.py). None means unknown: see usual_periods.
    opening_periods: Optional[list[dict[str, Any]]] = None
    # When its own hours are unknown, the hours places of its kind usually keep (config usual_hours: a museum
    # 10:00-17:00), so a visit isn't planned at 8 AM or 9 PM. For scheduling only: never stored or shown as its
    # hours. None with no hours of its own either: treated as open.
    usual_periods: Optional[list[dict[str, Any]]] = None
    business_status: Optional[str] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    opening_hours: Optional[str] = None  # OSM's opening_hours tag as written ("Mo-Su 09:00-20:00")
    # Where the hours came from when not OSM: "tomtom" (places/tomtom.py), written in OSM's format above.
    hours_source: Optional[str] = None
    address: Optional[str] = None
    summary: Optional[str] = None  # what it is, in a line: Wikipedia's short description or OSM's description tag
    wikidata: Optional[str] = None  # "Q48435"; places with one share it as their id across sources
    notability: int = 0  # Wikidata sitelinks: how many Wikipedia editions cover it (fame, in place of reviews)
    brand: Optional[str] = None  # OSM brand tag: set on chain branches
    country_code: Optional[str] = None  # ISO 3166-1 alpha-2, lowercase
    town: Optional[str] = None  # the city/town/village it is in
    image_url: Optional[str] = None  # Wikimedia Commons photo, when Wikidata has one
    # A photo found for the place's card later (places/photos.py) is stored with the trip, with the credit its
    # license requires; photo_checked means it was looked for (none found: the card shows a map), so it never is again.
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    photo_checked: bool = False
    includes: tuple[str, ...] = ()  # famous things inside it, folded into this visit (the Pietà in St. Peter's)
    population: Optional[int] = None  # settlements found by the destination search (Wikidata)
    area: bool = False  # a town or region rather than a specific place (must-visit lookups set this)
    # Places in the stored destination list (places/destination_rules.py): why it is worth a trip of its own, rated
    # once when the list is built. tier: "major", "medium", "small" (cities by size), "town" (a smaller place known
    # for tourism) or "sight" (a national park, World Heritage Site or famous attraction); worth_score 0-100;
    # worth_reason in a few words ("Ski town"); extent_km, how far the city reaches from its center (a metro
    # area for a big one: Los Angeles takes in Long Beach and Pasadena). None for places found any other way.
    tier: Optional[str] = None
    worth_score: Optional[float] = None
    worth_reason: Optional[str] = None
    extent_km: Optional[float] = None

    def merge(self, other: "Place") -> None:
        """Fill fields this sighting lacks from another sighting of the same place (e.g. a Wikipedia
        result gets OSM's opening hours and cuisines, an OSM result gets Wikidata's fame and photo)."""
        if self.opening_hours is None and other.opening_hours is not None:
            self.hours_source = other.hours_source
        for name in ("opening_periods", "website", "phone", "opening_hours", "address", "summary", "wikidata", "brand", "country_code",
                     "town", "image_url", "rating", "price_level", "primary_type", "fee", "charge",
                     "image_credit", "image_credit_url"):
            if getattr(self, name) is None and getattr(other, name) is not None:
                setattr(self, name, getattr(other, name))
        self.types = tuple(dict.fromkeys(self.types + other.types))
        self.includes = tuple(dict.fromkeys(self.includes + other.includes))
        self.notability = max(self.notability, other.notability)
        self.photo_checked = self.photo_checked or other.photo_checked
        self.user_rating_count = max(self.user_rating_count, other.user_rating_count)

    def is_open_for(self, weekday: int, start_min: int, end_min: int) -> bool:
        """Whether the place is open for the whole of [start_min, end_min] on weekday (0 = Sunday): by its own
        hours, else the usual hours of its kind, else (nothing known) yes."""
        periods = self.opening_periods or self.usual_periods
        if not periods:
            return True
        start = weekday * MINUTES_PER_DAY + start_min
        end = weekday * MINUTES_PER_DAY + end_min
        for period in periods:
            opened = period.get("open")
            if not opened:
                continue
            closed = period.get("close")
            if closed is None:
                return True  # "open 24 hours"
            o = opened.get("day", 0) * MINUTES_PER_DAY + opened.get("hour", 0) * 60 + opened.get("minute", 0)
            c = closed.get("day", 0) * MINUTES_PER_DAY + closed.get("hour", 0) * 60 + closed.get("minute", 0)
            if c <= o:
                c += MINUTES_PER_WEEK  # wraps past Saturday night
            for shift in (0, MINUTES_PER_WEEK):
                if o <= start + shift and end + shift <= c:
                    return True
        return False
