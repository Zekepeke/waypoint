"""Opening hours as the assistant reports them: open, closed, or unknown, never assumed.

The planner treats unknown hours as "always open" so it doesn't drop places with no hours tagged (most of OSM).
The assistant must not: a place with no hours listed is reported as unknown, not as open. Hours are OSM's tags
for an ordinary week (holidays and seasonal rules aren't read), at local wall-clock time.
"""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

from recommendation_system.domain.place import MINUTES_PER_DAY, LatLng, Place
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.scheduling.timing import sunday_weekday

Periods = list[dict[str, Any]]


def periods_for(opening_hours: Optional[str], opening_periods: Optional[Periods] = None) -> Optional[Periods]:
    """Parsed periods (day 0 = Sunday); [] = closed every day; None = no usable hours."""
    if opening_periods is not None:
        return opening_periods
    return parse_opening_hours(opening_hours)


def minutes(hhmm: str) -> int:
    hours, mins = hhmm.split(":")
    return int(hours) * 60 + int(mins)


def is_open_at(periods: Optional[Periods], day: date, start: str, end: Optional[str] = None) -> Optional[bool]:
    """Open for the whole of start..end (or at the minute `start`) on that date. None when the hours are unknown."""
    if periods is None:
        return None
    if not periods:
        return False
    start_min = minutes(start)
    end_min = minutes(end) if end else start_min
    if end_min < start_min:  # runs past midnight
        end_min += MINUTES_PER_DAY
    # Place.is_open_for is the planner's own check (spans past midnight, wrapping the week); it only reads
    # opening_periods.
    probe = Place(id="", name="", location=LatLng(0.0, 0.0), opening_periods=periods)
    return probe.is_open_for(sunday_weekday(day), start_min, end_min)


def _clock(total_minutes: int) -> str:
    return f"{total_minutes // 60:02d}:{total_minutes % 60:02d}"


def hours_on(periods: Optional[Periods], day: date) -> Optional[list[str]]:
    """The spans that open on that date's weekday, e.g. ["09:00-18:00"], ["18:00-02:00 (next day)"].
    [] = closed that day; None = hours unknown."""
    if periods is None:
        return None
    weekday = sunday_weekday(day)
    spans: list[str] = []
    for period in periods:
        opened = period.get("open") or {}
        closed = period.get("close")
        if closed is None:
            return ["open 24 hours"]
        if opened.get("day") != weekday:
            continue
        start = opened.get("hour", 0) * 60 + opened.get("minute", 0)
        end = closed.get("hour", 0) * 60 + closed.get("minute", 0)
        label = f"{_clock(start)}-{_clock(end) if end else '24:00'}"
        if closed.get("day") != weekday and end:
            label += " (next day)"
        spans.append(label)
    return sorted(spans)
