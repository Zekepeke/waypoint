"""A real-world place from Google Places, normalized."""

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
    rating: Optional[float] = None
    user_rating_count: int = 0
    price_level: Optional[int] = None  # 0 (free) .. 4 (very expensive)
    # Raw `regularOpeningHours.periods` from Places: [{"open": {day, hour, minute}, "close": {...}}],
    # day 0 = Sunday. None means unknown (treated as open).
    opening_periods: Optional[list[dict[str, Any]]] = None
    business_status: Optional[str] = None
    website: Optional[str] = None
    address: Optional[str] = None
    summary: Optional[str] = None

    def is_open_for(self, google_day: int, start_min: int, end_min: int) -> bool:
        """Whether the place is open for the whole of [start_min, end_min] on google_day (0 = Sunday)."""
        if not self.opening_periods:
            return True
        start = google_day * MINUTES_PER_DAY + start_min
        end = google_day * MINUTES_PER_DAY + end_min
        for period in self.opening_periods:
            opened = period.get("open")
            if not opened:
                continue
            closed = period.get("close")
            if closed is None:
                return True  # Places' encoding of "open 24 hours"
            o = opened.get("day", 0) * MINUTES_PER_DAY + opened.get("hour", 0) * 60 + opened.get("minute", 0)
            c = closed.get("day", 0) * MINUTES_PER_DAY + closed.get("hour", 0) * 60 + closed.get("minute", 0)
            if c <= o:
                c += MINUTES_PER_WEEK  # wraps past Saturday night
            for shift in (0, MINUTES_PER_WEEK):
                if o <= start + shift and end + shift <= c:
                    return True
        return False
