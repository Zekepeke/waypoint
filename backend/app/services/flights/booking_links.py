"""Where to book a trip's flight: a direct airline (or agency) link from Ignav's booking-links lookup, asked for when
the traveler taps Book (POST /trips/{tripId}/flights/{flightId}/booking-link).

Each tap tries, in order:
  1. id: the flight's ignav_id (Ignav flights only). An ignav_id is a short-lived handoff token from the fare search
     that found the flight, so on a trip saved days ago it is usually gone (404 ignav_id_not_found).
  2. manual: the flight's own details (airports, date, the first segment's carrier and flight number), once.
  3. fallback: a Google Flights search for the route and date, marked fallback=True.

One log line per tap says which path answered and why the ones before it didn't:

    flight_booking path=manual flight=ORD->GUA reason=id:404:ignav_id_not_found
    flight_booking path=fallback flight=ORD->GUA reason=id:network,manual:404:itinerary_not_found

Links found are kept for 10 minutes per flight (in memory, per process); a fallback isn't kept, so the next tap
asks Ignav again.
"""

from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from datetime import date
from typing import Hashable, Optional
from urllib.parse import quote

from app.errors import FlightNotFound
from app.schemas.flights import FlightBookingLink, FlightRouteResult, FlightSegment
from app.schemas.trips import TripOut
from app.services.flights.call_log import route_text
from app.services.flights.ignav import (
    IgnavBookingLink,
    IgnavBookingOption,
    IgnavClient,
    IgnavError,
    ManualBookingLookup,
)
from recommendation_system.places.cache import TTLCache

logger = logging.getLogger("app.services.flights.calls")

# Each lookup is one call, and a tap makes at most two: kept short so the traveler isn't left waiting on the tab.
BOOKING_TIMEOUT_S = 8.0
CACHE_TTL_S = 600.0
BOOKABLE_PROVIDERS = ("ignav", "duffel")

_links: TTLCache[FlightBookingLink] = TTLCache(CACHE_TTL_S, max_items=2000)

_IATA = re.compile(r"^[A-Z]{3}$")
_DAY = re.compile(r"^\d{4}-\d{2}-\d{2}")
_CARRIER = re.compile(r"^[A-Z0-9]{2}$")
_NUMBER = re.compile(r"^\d{1,4}[A-Z]?$")
_CARRIER_AND_NUMBER = re.compile(r"^([A-Z]{2}|[A-Z]\d|\d[A-Z])(\d{1,4}[A-Z]?)$")
_IGNAV_ERROR_CODE = re.compile(r'"code"\s*:\s*"([A-Za-z0-9_]+)"')


def get_booking_client() -> IgnavClient:
    """The Ignav client Book uses (a dependency, so tests can hand in their own)."""
    return IgnavClient(timeout=BOOKING_TIMEOUT_S)


def clear_cache() -> None:
    _links.clear()


@dataclass(frozen=True)
class TripFlight:
    """A flight stored with a trip, with what the trip says about when it flies."""

    flight: FlightRouteResult
    round_trip: bool  # searched as a round trip: the fare includes a flight home
    depart_date: Optional[str] = None  # YYYY-MM-DD, when the flight's own segments don't say
    return_date: Optional[str] = None


def find_trip_flight(trip: TripOut, flight_id: str) -> TripFlight:
    """The trip's flight with this id: its main flight and the options found for it, or one of its side trips'.
    FlightNotFound when it has none by that id, or it isn't one a provider sells (an estimate, an imported booking)."""
    wanted = flight_id.strip()
    candidates: list[TripFlight] = []
    route = trip.flight_route
    if route is not None and route.has_flight:
        round_trip = trip.end_date > trip.start_date
        depart, back = trip.start_date.isoformat(), trip.end_date.isoformat() if round_trip else None
        for f in [route.flight, *route.options, *route.additional_suggestions]:
            if f is not None:
                candidates.append(TripFlight(f, round_trip, depart, back))
    side = trip.side_trip_flights
    if side is not None:
        for leg in side.legs:
            for f in [leg.flight, *leg.options]:
                if f is not None:
                    candidates.append(TripFlight(f, leg.kind == "round_trip", leg.depart_date, leg.return_date))

    found = next((c for c in candidates if (c.flight.id or "").strip() == wanted), None)
    if found is None:  # ids compared the way the trip's own routes compare them
        found = next((c for c in candidates if (c.flight.id or "").strip().upper() == wanted.upper()), None)
    if found is None:
        raise FlightNotFound()
    f = found.flight
    if f.estimated or not f.is_live or f.provider not in BOOKABLE_PROVIDERS:
        raise FlightNotFound("That flight isn't one that can be booked.")
    return found


async def booking_link(found: TripFlight, client: IgnavClient) -> FlightBookingLink:
    """The link Book opens for this flight: from Ignav by its ignav_id, then by its details, else a Google Flights
    search (fallback=True). Never raises for a failed lookup; every path is logged."""
    flight = found.flight
    route = route_text(flight.origin_airport.iata, flight.destination_airport.iata)
    manual = manual_lookup(found)
    key = _cache_key(found, manual)
    if key is not None:
        cached = _links.get(key)
        if cached is not None:
            _log("cache", route, [])
            return cached

    reasons: list[str] = []
    if not client.is_configured:
        reasons.append("not_configured")
    else:
        ignav_id = (flight.id or "").strip() if flight.provider == "ignav" else ""
        if ignav_id:
            options, why = await _lookup(client, ignav_id=ignav_id)
            if options:
                result = _result(options, partial_floor=False)
                return _found("id", route, reasons, key, result)
            reasons.append(f"id:{why}")
        if manual is None:
            reasons.append("manual:missing_details")
        else:
            options, why = await _lookup(client, manual=manual)
            if options:
                outbound_only = found.round_trip and manual.inbound_flight_number is None
                result = _result(options, partial_floor=outbound_only)
                return _found("manual", route, reasons, key, result)
            reasons.append(f"manual:{why}")

    _log("fallback", route, reasons)
    return FlightBookingLink(url=google_flights_url(found), provider="Google Flights", fallback=True)


async def _lookup(
    client: IgnavClient, *, ignav_id: Optional[str] = None, manual: Optional[ManualBookingLookup] = None,
) -> tuple[list[IgnavBookingOption], str]:
    """Ignav's booking options, and when there are none, why ("no_links", "404:ignav_id_not_found", "network")."""
    try:
        options = await client.booking_links(ignav_id=ignav_id, manual=manual)
    except IgnavError as exc:
        return [], _why(exc)
    except Exception as exc:  # a malformed answer: Book still opens something
        logger.warning("flight_booking lookup raised %r", exc)
        return [], type(exc).__name__
    return options, "" if options else "no_links"


def _why(exc: IgnavError) -> str:
    if exc.status_code is None:
        return "network"
    code = _IGNAV_ERROR_CODE.search(str(exc))
    return f"{exc.status_code}:{code.group(1)}" if code else str(exc.status_code)


def _found(path: str, route: str, reasons: list[str], key: Optional[Hashable], result: FlightBookingLink
           ) -> FlightBookingLink:
    _log(path, route, reasons)
    if key is not None:
        _links.put(key, result)
    return result


def _log(path: str, route: str, reasons: list[str]) -> None:
    line = f"flight_booking path={path} flight={route}" + (f" reason={','.join(reasons)}" if reasons else "")
    (logger.warning if path == "fallback" else logger.info)(line)


def _result(options: list[IgnavBookingOption], partial_floor: bool) -> FlightBookingLink:
    link, partial = choose_link(options)
    return FlightBookingLink(url=link.url, provider=link.provider_name or None, partial=partial or partial_floor)


def choose_link(options: list[IgnavBookingOption]) -> tuple[IgnavBookingLink, bool]:
    """The link to open, and whether it books only part of the trip. A booking that covers every leg Ignav answered
    for comes first; without one (each leg sold separately), the outbound flight's booking, marked partial. Among
    the links of those bookings, an airline's link to the exact flight first, then Ignav's order."""
    every_leg = {leg for o in options for leg in o.legs}
    whole = [o for o in options if every_leg <= set(o.legs)]
    partial = not whole
    pool = whole or [o for o in options if "outbound" in o.legs] or options[:1]
    links = [link for o in pool for link in o.links]
    best = min(enumerate(links), key=lambda il: (il[1].provider_type != "airline",
                                                 il[1].specificity != "exact_flight", il[0]))[1]
    return best, partial


def manual_lookup(found: TripFlight) -> Optional[ManualBookingLookup]:
    """The flight's details as Ignav's manual lookup takes them, or None when something it needs isn't known. Ignav
    takes one flight number per direction, so a connecting flight is described by its first segment, from the first
    airport to the last; the way home only when its own segments were kept (Duffel's round trips)."""
    f = found.flight
    first = f.segments[0] if f.segments else None
    last = f.segments[-1] if f.segments else None
    origin = (first.origin.iata if first else f.origin_airport.iata).upper()
    destination = (last.destination.iata if last else f.destination_airport.iata).upper()
    depart = _day(first.departing_at if first else None) or _day(found.depart_date)
    outbound = carrier_and_number(first, f.flight_number) if first else None
    if not (_IATA.match(origin) and _IATA.match(destination) and depart and outbound):
        return None

    return_date = inbound_code = inbound_number = None
    if found.round_trip and f.return_segments:
        back = f.return_segments[0]
        inbound = carrier_and_number(back, back.flight_number)
        back_day = _day(back.departing_at) or _day(found.return_date)
        if inbound and back_day:
            return_date, (inbound_code, inbound_number) = back_day, inbound
    return ManualBookingLookup(
        origin=origin, destination=destination, departure_date=depart,
        outbound_carrier_code=outbound[0], outbound_flight_number=outbound[1],
        return_date=return_date, inbound_carrier_code=inbound_code, inbound_flight_number=inbound_number,
    )


def carrier_and_number(segment: FlightSegment, fallback_number: str = "") -> Optional[tuple[str, str]]:
    """("UA", "987") from a segment whose flight number reads "UA 987", "UA987" or "987" (with airline_code "UA")."""
    code = (segment.airline_code or "").strip().upper()
    text = re.sub(r"\s+", "", (segment.flight_number or fallback_number or "").upper())
    if code and text.startswith(code) and _NUMBER.match(text[len(code):]):
        number = text[len(code):]
    elif _NUMBER.match(text):
        number = text
    else:
        match = _CARRIER_AND_NUMBER.match(text)
        if not match:
            return None
        code, number = code or match.group(1), match.group(2)
    if not _CARRIER.match(code):
        return None
    return code, number


def google_flights_url(found: TripFlight) -> str:
    """A Google Flights search from the flight's first airport to its last on its day."""
    f = found.flight
    first = f.segments[0] if f.segments else None
    day = _day(first.departing_at if first else None) or _day(found.depart_date)
    q = f"Flights to {f.destination_airport.iata} from {f.origin_airport.iata}" + (f" on {day}" if day else "")
    return f"https://www.google.com/travel/flights?q={quote(q)}"


def _day(text: Optional[str]) -> Optional[str]:
    if not text or not _DAY.match(text):
        return None
    try:
        return date.fromisoformat(text[:10]).isoformat()
    except ValueError:
        return None


def _cache_key(found: TripFlight, manual: Optional[ManualBookingLookup]) -> Optional[Hashable]:
    """Per ignav_id for Ignav's flights (whichever lookup answered for it), per flight details for the others."""
    f = found.flight
    if f.provider == "ignav" and f.id:
        return ("ignav", f.id.strip(), found.round_trip)
    if manual is not None:
        return ("manual", tuple(sorted(manual.body().items())), found.round_trip)
    return None
