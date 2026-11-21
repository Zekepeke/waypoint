"""A flight the traveler booked themselves as the trip's flight (Sprint 3 Story 8). A destination trip shows one flight
to its destination (the trip's `flightRoute`, found by the flight search). When an imported flight booking lands on
the trip's first day, it is that flight: it takes the place of the one suggested, which is kept (`suggestedFlightRoute`)
and comes back when the booking is removed.

Only the first one saved replaces it (a later one, such as a connection, is a stop on the plan like any booking).
Nothing of the booking that's the travelers' own (its confirmation number) goes into `flightRoute`: it's on the pinned
item, which visitors and copies never get.
"""

from __future__ import annotations

from typing import Any, Optional

from google.cloud.firestore import DELETE_FIELD

from app.schemas.bookings import BookingCreate
from app.schemas.flights import AirportLocation, FlightRouteResponse, FlightRouteResult, FlightSegment
from app.schemas.pinned_items import PinnedItem
from app.services.flights.airports import get_airport_location

PROVIDER = "booking"  # FlightRouteResult.provider of a booked flight
SUGGESTED = "suggestedFlightRoute"  # the trip field the suggested flight waits in while a booked one replaces it


def booked_id(item_id: str) -> str:
    """The booked flight's id in `flightRoute`: its pinned item's, so removing the item finds it."""
    return f"booking-{item_id}"


def is_booked(stored: object) -> bool:
    """Whether a stored flightRoute is a booked flight."""
    return isinstance(stored, dict) and stored.get("provider") == PROVIDER


def _airport(code: Optional[str], venue_name: str, venue_lat: float, venue_lng: float) -> Optional[AirportLocation]:
    """An airport by its code. One the airport list doesn't have is placed at the booking's place when that's this
    airport (the traveler picked it in the review), else left without a position (the map uses the city's)."""
    if code is None:
        return None
    airport = get_airport_location(code)
    if airport.latitude or airport.longitude:
        return airport
    if f"({code})" in venue_name or venue_name.upper().startswith(code):
        return AirportLocation(iata=code, name=venue_name, latitude=venue_lat, longitude=venue_lng)
    return AirportLocation(iata=code, name=f"{code} Airport", latitude=0.0, longitude=0.0)


def flight_route(body: BookingCreate) -> Optional[FlightRouteResponse]:
    """The booking as a trip's flight, or None when it isn't a flight or doesn't say both airports. Looks airports up
    (the list may load from Firestore once), so it's built before the save's transaction."""
    flight = body.flight
    if body.type != "flight" or flight is None or body.start_time is None or body.end_time is None:
        return None
    venue = body.venue
    origin = _airport(flight.from_airport, venue.name, venue.lat, venue.lng)
    destination = _airport(flight.to_airport, venue.name, venue.lat, venue.lng)
    if origin is None or destination is None:
        return None
    airline = flight.airline or "Your flight"
    number = flight.flight_number or ""
    arrives_on = body.end_date or body.date
    segment = FlightSegment(
        origin=origin, destination=destination, airline=airline, flight_number=number,
        departing_at=f"{body.date.isoformat()}T{body.start_time}:00",
        arriving_at=f"{arrives_on.isoformat()}T{body.end_time}:00",
        duration="",  # the confirmation's times are each airport's own: no time zones to tell the length by
    )
    known = [a for a in (origin, destination) if a.latitude or a.longitude]
    result = FlightRouteResult(
        id=f"{origin.iata}_{destination.iata}_{number.replace(' ', '')}",
        origin_airport=origin, destination_airport=destination, airline=airline, flight_number=number,
        duration_text="", stops=0, segments=[segment],
        waypoints=[{"lat": a.latitude, "lng": a.longitude} for a in known] if len(known) == 2 else [],
        is_live=False, provider=PROVIDER,
    )
    return FlightRouteResponse(has_flight=True, flight=result, options=[result], provider=PROVIDER, picked=True)


def on_add(data: dict[str, Any], item: PinnedItem, route: Optional[FlightRouteResponse],
           first_day: Any) -> tuple[dict[str, Any], PinnedItem]:
    """The trip's changes for a booking being saved (inside its transaction, `data` the trip as read), and the item
    as saved: a flight landing on the trip's first day becomes its flight, unless a booked one already is."""
    if route is None or route.flight is None or data.get("tripType") != "destination" or item.date != first_day:
        return {}, item
    current = data.get("flightRoute")
    if is_booked(current):
        return {}, item
    flight = route.flight.model_copy(update={"id": booked_id(item.id)})
    stored = route.model_copy(update={"flight": flight, "options": [flight]})
    updates = {
        "flightRoute": stored.model_dump(by_alias=True, mode="json", exclude={"trip_version"}),
        SUGGESTED: current if isinstance(current, dict) else DELETE_FIELD,
    }
    return updates, item.model_copy(update={"replaces_flight": True})


def on_remove(data: dict[str, Any], item: PinnedItem) -> dict[str, Any]:
    """The trip's changes for a booking being removed: the suggested flight back in place of the booked one. Left as
    it is when the trip's flight was changed since (a new search, a version restored)."""
    if not item.replaces_flight:
        return {}
    updates: dict[str, Any] = {SUGGESTED: DELETE_FIELD} if SUGGESTED in data else {}
    current = data.get("flightRoute")
    flight = current.get("flight") if isinstance(current, dict) else None
    if isinstance(flight, dict) and flight.get("id") == booked_id(item.id):
        suggested = data.get(SUGGESTED)
        updates["flightRoute"] = suggested if isinstance(suggested, dict) else DELETE_FIELD
    return updates
