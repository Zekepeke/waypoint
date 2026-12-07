"""What someone who isn't on a trip sees when they open it shared (a public link, Browse Trips): the plan, but not
when it happens or the real bookings it was planned around.

- Dates: every date in the response moves so the trip starts on ANCHOR, keeping the days' order and gaps; the page
  shows them as Day 1, Day 2... (TripOut.details_hidden tells it to). When the trip was made and edited stays real.
- Hotels and flights: each becomes a generic "Hotel" or "Flight" with its price kept (and a stable stand-in id, so
  which one is chosen still lines up), so the trip's cost still counts them. Names, airlines, flight numbers, times,
  photos, booking links and exact locations are left out.

The trip's members (its owner, editors and viewers it was shared with by invite) see everything as it is.
"""

from __future__ import annotations

import hashlib
import re
from datetime import date, timedelta
from typing import Any, TypeVar

from pydantic import BaseModel

from app.schemas.flights import FlightRouteResponse, FlightRouteResult, SideTripLeg
from app.schemas.hotels import HotelOption
from app.schemas.trips import TripOut
from app.schemas.users import UserOut

# Day 1 of every trip a visitor sees (a Monday). Only the page's "Day N" labels are shown, never this.
ANCHOR = date(2000, 1, 3)

# When the trip was made, edited, searched: not when it happens, so left as they are.
_KEEP = {"createdAt", "updatedAt", "generatedAt", "searchedAt", "joinedAt", "invitedAt", "respondedAt", "savedAt"}
_DATE = re.compile(r"^(\d{4})-(\d{2})-(\d{2})(.*)$", re.DOTALL)

M = TypeVar("M", bound=BaseModel)


def hides_details(trip: TripOut, caller: UserOut) -> bool:
    """Whether the caller sees the trip as a visitor: anyone who isn't one of its members."""
    return caller.uid not in trip.trip_members


def _stand_in_id(kind: str, real_id: str | None) -> str:
    digest = hashlib.sha256(f"{kind}:{real_id or ''}".encode()).hexdigest()[:12]
    return f"{kind}-{digest}"


def generic_hotel(hotel: HotelOption) -> HotelOption:
    return HotelOption(
        id=_stand_in_id("hotel", hotel.id),
        name="Hotel",
        property_type="hotel",
        price_per_night_usd=hotel.price_per_night_usd,
        total_price_usd=hotel.total_price_usd,
        currency=hotel.currency,
        price_formatted=hotel.price_formatted,
        is_benchmark_price=hotel.is_benchmark_price,
        tier=hotel.tier,
        provider="hidden",
    )


def generic_flight(flight: FlightRouteResult) -> FlightRouteResult:
    return FlightRouteResult(
        id=_stand_in_id("flight", flight.id or f"{flight.airline}{flight.flight_number}{flight.price_usd}"),
        origin_airport=flight.origin_airport,
        destination_airport=flight.destination_airport,
        airline="Flight",
        flight_number="",
        price_usd=flight.price_usd,
        price_formatted=flight.price_formatted,
        duration_text=flight.duration_text,
        stops=flight.stops,
        waypoints=flight.waypoints,
        is_live=flight.is_live,
        estimated=flight.estimated,
    )


def _scrub(value: Any) -> Any:
    """Hotels and flights anywhere in the value made generic."""
    if isinstance(value, HotelOption):
        return generic_hotel(value)
    if isinstance(value, FlightRouteResult):
        return generic_flight(value)
    if isinstance(value, BaseModel):
        changes = {name: _scrub(getattr(value, name)) for name in type(value).model_fields}
        if isinstance(value, (FlightRouteResponse, SideTripLeg)):
            changes["preferred_match"] = None  # names the airline
        if isinstance(value, TripOut):
            changes["details_hidden"] = True  # the page shows Day 1, Day 2... instead of the (moved) dates
        return value.model_copy(update=changes)
    if isinstance(value, list):
        return [_scrub(item) for item in value]
    if isinstance(value, dict):
        return {key: _scrub(item) for key, item in value.items()}
    return value


def _shift_text(text: str, delta: timedelta) -> str:
    match = _DATE.match(text)
    if not match:
        return text
    try:
        day = date(int(match.group(1)), int(match.group(2)), int(match.group(3)))
    except ValueError:
        return text
    return (day - delta).isoformat() + match.group(4)


def shift_dates(value: Any, delta: timedelta) -> Any:
    """Every date in a JSON-like value (and its keys) moved back by `delta`, its time of day kept; when things
    happened (createdAt...) left as they are. Also used to move a copied trip's plan to its new dates."""
    return _shift(value, delta)


def _shift(value: Any, delta: timedelta) -> Any:
    if isinstance(value, str):
        return _shift_text(value, delta)
    if isinstance(value, list):
        return [_shift(item, delta) for item in value]
    if isinstance(value, dict):
        return {_shift_text(key, delta): (item if key in _KEEP else _shift(item, delta)) for key, item in value.items()}
    return value


def _without_pinned(value: Any) -> Any:
    """Pinned items (an event's tickets, and their stops in the plan) are the members' own: left out for a visitor."""
    if isinstance(value, list):
        return [_without_pinned(item) for item in value
                if not (isinstance(item, dict) and item.get("source") == "pinned")]
    if isinstance(value, dict):
        return {key: [] if key == "pinnedItems" else _without_pinned(item) for key, item in value.items()}
    return value


def for_visitor(value: M, trip: TripOut) -> M:
    """The response as a visitor sees it (see the module docstring)."""
    scrubbed = _scrub(value)
    delta = trip.start_date - ANCHOR
    shifted = _shift(_without_pinned(scrubbed.model_dump(mode="json", by_alias=True)), delta)
    return type(value).model_validate(shifted)
