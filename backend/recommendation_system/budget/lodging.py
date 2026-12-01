"""Places to stay and real fares, per traveler: a room's price split among the people sharing it, and the flights the
trip actually has in place of the distance estimates.

Hotel prices are for one room (searched for the room's guests, app/services/hotels), so the group's lodging is a
room's price times the trip's rooms, and what one traveler pays is that over the travelers. The budget is per
traveler, so the plan is fitted against each traveler's share (engine.plan).

`LiveCosts` is what the trip has picked since it was planned (its flight, its side trips' flights, its hotels, who
is going and how they share rooms); app/services/trip_costs.py reads it off the trip, and current_budget prices the
plan with it, so the plan, the trip page, the trip's card and the assistant all count the same total.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Optional, Sequence


@dataclass(frozen=True)
class Lodging:
    per_traveler_usd: float  # what each traveler's share comes to, on average (rooms can hold different numbers)
    group_usd: float  # every room, the whole trip
    room_stay_usd: float  # one room, the whole trip
    included: bool  # from the trip's own hotel prices, not the estimate


@dataclass(frozen=True)
class LiveCosts:
    """What the trip has in place now, for pricing its plan. Fares are per traveler; hotel prices per room."""

    travelers: int = 1
    rooms: int = 1
    home_fare_usd: Optional[float] = None  # the flight there and back, when it has a real fare
    side_fares_usd: list[Optional[float]] = field(default_factory=list)  # per side-trip leg (None: no fare)
    room_stay_usd: Optional[float] = None  # one room, over the nights that have a hotel price
    unpriced_nights: int = 0  # nights with no hotel price (estimated); only counted when room_stay_usd is set


def clamp_rooms(travelers: int, rooms: int) -> tuple[int, int]:
    """At least one traveler, and between one room and one each."""
    travelers = max(1, travelers)
    return travelers, max(1, min(rooms, travelers))


def lodging_for(
    room_rate_per_night: Optional[float], nights: int, travelers: int, rooms: int,
    room_stay_usd: Optional[float] = None, unpriced_nights: int = 0,
) -> Optional[Lodging]:
    """The trip's lodging from a room's real price for the stay when there is one (with the estimate for nights it
    doesn't cover), else from the room rate estimate. None when there's neither (no estimate, no nights)."""
    travelers, rooms = clamp_rooms(travelers, rooms)
    if room_stay_usd is not None and room_stay_usd > 0:
        extra = (room_rate_per_night or 0.0) * max(0, unpriced_nights)
        room, included = room_stay_usd + extra, unpriced_nights <= 0
    elif room_rate_per_night is not None and nights > 0:
        room, included = room_rate_per_night * nights, False
    else:
        return None
    group = room * rooms
    return Lodging(per_traveler_usd=round(group / travelers, 2), group_usd=round(group, 2),
                   room_stay_usd=round(room, 2), included=included)


def side_trips_with_fares(estimate: float, fares: Sequence[Optional[float]]) -> float:
    """The side trips' cost with the real fares the legs have, and the estimate's share for the legs without one
    (the trip page's rule too, lib/tripCosts.ts). The estimate when no leg has a fare."""
    if not fares:
        return estimate
    priced = [f for f in fares if f is not None and f > 0]
    if not priced:
        return estimate
    missing = len(fares) - len(priced)
    return round(sum(priced) + estimate * missing / len(fares), 2)
