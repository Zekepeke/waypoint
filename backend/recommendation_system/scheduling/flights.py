"""Planning around the trip's flights (destination trips with a flight on the trip): nothing is planned before the
traveler has landed.

The trip's dates include its flights: the flight there leaves on the first day, and the flight home on the last
(which is the way home and nothing else: hub_trip.departure_day). So the first days go like this:

- a day the traveler is still in the air for (an overnight flight, a long connection) is spent getting there: no
  activities;
- the day they land is planned from config.day.arrival_buffer_min after landing (off the plane, through the airport, to
  the hotel), with only the meals still ahead of it: landing at 1 PM leaves the afternoon and dinner, landing at
  9 PM leaves nothing, and that day is spent getting there too;
- a side trip's flight lands on the first day at its destination: that day is planned from its landing the same way.

Without flight times (no flight found, flights switched off, a road trip) every day is a full day, as before.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import GenerateRequest

DAY_END = 24 * 60


@dataclass(frozen=True)
class Arrivals:
    """Which days are spent getting there, and from when each day the traveler lands can be planned."""

    in_transit: frozenset[date] = frozenset()
    starts: dict[date, int] = field(default_factory=dict)  # minutes after midnight


def _landing(when: datetime, config: RecommenderConfig) -> int:
    """The minute a day can be planned from after landing at `when` (past DAY_END: not that day at all)."""
    return when.hour * 60 + when.minute + config.day.arrival_buffer_min


def arrivals(request: GenerateRequest, dates: list[date], config: RecommenderConfig) -> Arrivals:
    """Arrivals for the trip's dates (its last day, the way home, is never one of them)."""
    times = request.flight_times
    if request.trip_type != "destination" or times is None or len(dates) < 2:
        return Arrivals()
    stay = dates[:-1]
    in_transit: set[date] = set()
    starts: dict[date, int] = {}

    def land(when: datetime, transit_before: bool) -> None:
        day, start = when.date(), _landing(when, config)
        if transit_before:
            in_transit.update(d for d in stay if d < day)
        if day not in stay:
            return
        if start >= config.day.sleep - config.day.buffer_min:
            in_transit.add(day)  # landed too late to do anything: the day goes to getting there
        elif start > config.day.wake:
            starts[day] = max(starts.get(day, 0), start)

    if times.arrive_at is not None:
        land(times.arrive_at, transit_before=True)
    for leg in times.legs:
        land(leg.arrive_at, transit_before=False)
    return Arrivals(frozenset(in_transit), {d: m for d, m in starts.items() if d not in in_transit})


def transit_title(origin: Optional[str], destination: str) -> str:
    """A day spent getting there: where from and where to ("Indianapolis → Barcelona")."""
    return f"{origin} → {destination}" if origin else f"Getting to {destination}"
