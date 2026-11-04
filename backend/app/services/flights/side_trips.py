"""Flights for a destination trip's extra destinations.

The main destination is the hub (flown to and from home as a round trip, see get_flight_route_2tier). Each extra
destination is a side trip from it:

- one extra: a round trip hub -> extra -> hub, searched as one round-trip fare (cheaper than two one-way flights);
- several extras: one-way hops hub -> extra 1 -> ... -> extra n, and the last extra flies back to the hub.

Every leg needs a flight. When one has none, the extras are not flown at all: they are treated as a road trip from the
hub, and the traveler is told so (`SideTripFlights.note`). A search that couldn't run (no flight provider configured)
says nothing either way, and the trip is planned as if the flights exist.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import date, datetime, timedelta, timezone
from typing import Awaitable, Callable, Optional, Sequence

from app.schemas.flights import FlightRouteResponse, SideTripFlights, SideTripLeg
from recommendation_system.scheduling.hub_trip import hub_blocks

logger = logging.getLogger(__name__)

# (origin city, destination city, depart, return or None, preferred airline) -> the flights found
SearchFn = Callable[[str, str, date, Optional[date], Optional[str]], Awaitable[FlightRouteResponse]]


def signature(hub: str, extras: Sequence[str], dates: Sequence[date], airline: Optional[str]) -> str:
    return "|".join([hub.strip().lower(), *(e.strip().lower() for e in extras), dates[0].isoformat(),
                     dates[-1].isoformat(), (airline or "").lower()])


def side_trip_legs(hub: str, extras: Sequence[str], dates: Sequence[date]) -> list[SideTripLeg]:
    """The flights the side trips need, dated by the days the plan gives each place (the flight is the morning the
    next place begins). Raises TripTooShort, as the plan itself would, when the trip has too few days."""
    blocks = hub_blocks(len(dates), len(extras), [0] * (len(extras) + 1))
    starts: list[date] = []  # when each block begins
    cursor = 0
    for block in blocks:
        starts.append(dates[cursor])
        cursor += block.days
    # blocks are: hub, extra 1, ..., extra n, the day home (no travel days when flying): the last extra flies back to
    # the hub the morning of the day home, the flight home leaves later that day
    places = [hub, *extras, hub]
    if len(extras) == 1:
        return [SideTripLeg(index=0, kind="round_trip", origin=hub, destination=extras[0],
                            depart_date=starts[1].isoformat(), return_date=starts[2].isoformat())]
    return [SideTripLeg(index=i, kind="one_way", origin=places[i], destination=places[i + 1],
                        depart_date=starts[i + 1].isoformat()) for i in range(len(places) - 1)]


def _road_note(legs: Sequence[SideTripLeg], hub: str, extras: Sequence[str]) -> str:
    missing = next(leg for leg in legs if not leg.has_flight)
    where = extras[0] if len(extras) == 1 else ", ".join(extras)
    return (f"No flight was found from {missing.origin} to {missing.destination}, so {where} "
            f"{'is' if len(extras) == 1 else 'are'} planned as a road trip from {hub} instead.")


async def find_side_trip_flights(
    hub: str, extras: Sequence[str], dates: Sequence[date], search: SearchFn, airline: Optional[str] = None,
    can_search: bool = True,
) -> Optional[SideTripFlights]:
    """Search a flight for every leg. None when flights can't be searched at all (nothing to base a road trip on)."""
    if not extras or not can_search:
        return None
    legs = side_trip_legs(hub, extras, dates)

    async def one(leg: SideTripLeg) -> SideTripLeg:
        depart = date.fromisoformat(leg.depart_date)
        back = date.fromisoformat(leg.return_date) if leg.return_date else None
        try:
            found = await search(leg.origin, leg.destination, depart, back, airline)
        except Exception as exc:  # a search that fails is a leg with no flight, with the reason kept
            logger.warning("Flight search %s -> %s failed: %r", leg.origin, leg.destination, exc)
            found = FlightRouteResponse(has_flight=False, fallback_reason=f"Search failed: {exc!r}")
        return leg.model_copy(update={
            "has_flight": bool(found.has_flight and found.flight), "flight": found.flight if found.has_flight else None,
            "options": found.options if found.has_flight else [], "provider": found.provider,
            "fallback_reason": found.fallback_reason,
        })

    done = list(await asyncio.gather(*(one(leg) for leg in legs)))
    sig = signature(hub, extras, dates, airline)
    if all(leg.has_flight for leg in done):
        return SideTripFlights(mode="flight", signature=sig, legs=done)
    return SideTripFlights(mode="road", note=_road_note(done, hub, extras), signature=sig, legs=done)


NO_FLIGHT_TRUSTED_FOR = timedelta(hours=6)  # a search that found nothing may only have been unlucky: ask again later


def _usable(stored: Optional[SideTripFlights], sig: str, now: datetime) -> bool:
    """Whether an earlier answer still stands: for the same search, and either flights were found (they stay found
    for the same dates) or "no flight" was found recently."""
    if stored is None or stored.signature != sig:
        return False
    if stored.mode == "flight":
        return True
    try:
        return now - datetime.fromisoformat(stored.searched_at or "") < NO_FLIGHT_TRUSTED_FOR
    except ValueError:
        return False


async def _search_flights(origin: str, destination: str, depart: date, back: Optional[date],
                          airline: Optional[str]) -> FlightRouteResponse:
    from app.services.flights.service import get_flight_route_2tier
    return await get_flight_route_2tier(origin, destination, depart, back, airline)


def _can_search() -> bool:
    from app.services.duffel.client import get_duffel_client
    from app.services.flights.ignav import get_ignav_client
    return bool(get_ignav_client().is_configured or get_duffel_client().is_configured)


async def resolve_side_trips(
    db, trip_id: str, stored: Optional[SideTripFlights], hub: str, extras: Sequence[str], dates: Sequence[date],
    airline: Optional[str] = None, refresh: bool = False, search: SearchFn = _search_flights,
    can_search: Optional[bool] = None, now: Optional[datetime] = None,
) -> Optional[SideTripFlights]:
    """The flights for a trip's extra destinations, from the stored answer when it is for this same search, else
    searched now and stored with the trip (no version bump: it is derived data, like the weather)."""
    now = now or datetime.now(timezone.utc)
    sig = signature(hub, extras, dates, airline) if extras and dates else ""
    if not refresh and _usable(stored, sig, now):
        return stored
    found = await find_side_trip_flights(hub, extras, dates, search, airline,
                                         can_search=_can_search() if can_search is None else can_search)
    if found is None:
        return None
    found.searched_at = now.isoformat()
    try:
        await asyncio.to_thread(lambda: db.collection("trips").document(trip_id).set(
            {"sideTripFlights": found.model_dump(by_alias=True, mode="json", exclude={"trip_version"})}, merge=True))
    except Exception as exc:
        logger.warning("Could not store side trip flights for trip %s: %r", trip_id, exc)
    return found
