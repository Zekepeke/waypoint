"""A booked flight as the trip's flight (services/booked_flights.py): what it's built into, when it takes the
suggested flight's place, and what removing it puts back. End to end on the emulator in test_bookings."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import pytest
from google.cloud.firestore import DELETE_FIELD

from app.schemas.bookings import BookedFlight, BookingCreate
from app.schemas.flights import FlightRouteResponse
from app.schemas.pinned_items import PinnedItem
from app.services import booked_flights
from app.services.flights import airports

FIRST_DAY = date(2026, 12, 19)
LGA = {"name": "LaGuardia Airport (LGA)", "lat": 40.7769, "lng": -73.874, "address": "Queens, NY"}
SUGGESTED = {"hasFlight": True, "provider": "duffel", "flight": {"id": "BDL_LGA_UA1"}, "options": []}


@pytest.fixture(autouse=True)
def _airport_list(monkeypatch: pytest.MonkeyPatch) -> None:
    """The built-in airport list only: no Firestore."""
    monkeypatch.setattr(airports, "_ensure_loaded", lambda: None)


def flight(**fields: Any) -> BookingCreate:
    body: dict[str, Any] = {
        "type": "flight", "title": "SSA 118 New Haven to New York", "date": FIRST_DAY.isoformat(),
        "startTime": "14:40", "endTime": "15:25", "confirmationNumber": "SKY4R7", "venue": LGA,
        "flight": {"fromAirport": "HVN", "toAirport": "LGA", "airline": "Sound & Skyline Air",
                   "flightNumber": "SSA 118"}, **fields}
    return BookingCreate.model_validate(body)


def item(**fields: Any) -> PinnedItem:
    return PinnedItem.model_validate({
        "id": "abc123", "title": "SSA 118", "date": FIRST_DAY.isoformat(), "startTime": "14:40", "endTime": "15:25",
        "venue": {"name": LGA["name"], "lat": LGA["lat"], "lng": LGA["lng"]}, "kind": "booking",
        "booking": {"type": "flight"}, "addedBy": "u1", "addedAt": datetime(2026, 11, 21, tzinfo=timezone.utc),
        **fields})


def trip(**fields: Any) -> dict[str, Any]:
    return {"tripType": "destination", "startDate": FIRST_DAY.isoformat(), "flightRoute": SUGGESTED, **fields}


# ---- reading a flight's details ----


@pytest.mark.parametrize(("raw", "kept"), [("ssa 118", "SSA 118"), ("AF7", "AF7"), ("B6 1234", "B6 1234"),
                                           ("Flight to Paris", None), ("", None)])
def test_a_flight_number_is_kept_only_as_printed(raw: str, kept: Any) -> None:
    assert BookedFlight(flight_number=raw).flight_number == kept


def test_airports_are_kept_only_as_codes() -> None:
    read = BookedFlight(from_airport="hvn", to_airport="LaGuardia")
    assert (read.from_airport, read.to_airport) == ("HVN", None)


# ---- the booking as the trip's flight ----


def test_a_booked_flight_is_built_from_the_confirmation() -> None:
    route = booked_flights.flight_route(flight())
    assert route is not None and route.booked and route.picked and route.has_flight
    booked = route.flight
    assert booked is not None and route.options == [booked]
    assert (booked.airline, booked.flight_number, booked.stops, booked.is_live) == (
        "Sound & Skyline Air", "SSA 118", 0, False)
    assert booked.price_usd is None  # what it cost isn't read: the budget keeps its estimate
    assert booked.destination_airport.iata == "LGA" and booked.destination_airport.latitude == pytest.approx(40.7769)
    segment = booked.segments[0]
    assert (segment.departing_at, segment.arriving_at) == ("2026-12-19T14:40:00", "2026-12-19T15:25:00")


def test_an_airport_not_on_the_list_has_no_position_unless_it_is_the_booking_place() -> None:
    route = booked_flights.flight_route(flight())
    assert route is not None and route.flight is not None
    origin = route.flight.origin_airport
    assert (origin.iata, origin.latitude, origin.longitude) == ("HVN", 0.0, 0.0)  # the map uses the city's
    assert route.flight.waypoints == []

    picked = {"name": "Tweed-New Haven Airport (HVN)", "lat": 41.2638, "lng": -72.8868}
    route = booked_flights.flight_route(flight(venue=picked, flight={"fromAirport": "HVN", "toAirport": "LGA"}))
    assert route is not None and route.flight is not None
    assert route.flight.origin_airport.latitude == pytest.approx(41.2638)
    assert route.flight.airline == "Your flight" and route.flight.flight_number == ""
    assert len(route.flight.waypoints) == 2


@pytest.mark.parametrize("fields", [
    {"flight": None},
    {"flight": {"fromAirport": "HVN"}},
    {"type": "tour"},
])
def test_without_both_airports_its_only_a_stop(fields: dict[str, Any]) -> None:
    assert booked_flights.flight_route(flight(**fields)) is None


def test_on_the_first_day_it_takes_the_suggested_flights_place() -> None:
    route = booked_flights.flight_route(flight())
    updates, saved = booked_flights.on_add(trip(), item(), route, FIRST_DAY)
    assert saved.replaces_flight
    assert updates[booked_flights.SUGGESTED] == SUGGESTED
    stored = FlightRouteResponse.model_validate(updates["flightRoute"])
    assert stored.booked and stored.flight is not None and stored.flight.id == "booking-abc123"
    assert "SKY4R7" not in str(updates["flightRoute"])  # the confirmation number stays on the item


def test_with_no_suggested_flight_there_is_nothing_to_keep() -> None:
    updates, _ = booked_flights.on_add(trip(flightRoute=None), item(), booked_flights.flight_route(flight()),
                                       FIRST_DAY)
    assert updates[booked_flights.SUGGESTED] is DELETE_FIELD


@pytest.mark.parametrize(("data", "day"), [
    (trip(), date(2026, 12, 20)),  # a flight later in the trip is a stop, not how the trip gets there
    (trip(tripType="road"), FIRST_DAY),
    (trip(flightRoute={"provider": "booking", "flight": {"id": "booking-other"}}), FIRST_DAY),  # one booked already
])
def test_otherwise_the_trips_flight_stays(data: dict[str, Any], day: date) -> None:
    updates, saved = booked_flights.on_add(data, item(date=day.isoformat()), booked_flights.flight_route(flight()),
                                           FIRST_DAY)
    assert updates == {} and not saved.replaces_flight


def test_removing_it_brings_the_suggested_flight_back() -> None:
    route = booked_flights.flight_route(flight())
    updates, saved = booked_flights.on_add(trip(), item(), route, FIRST_DAY)
    after = {**trip(), **updates}
    assert booked_flights.on_remove(after, saved) == {"flightRoute": SUGGESTED, booked_flights.SUGGESTED: DELETE_FIELD}


def test_removing_it_when_there_was_no_suggestion_clears_the_flight() -> None:
    updates, saved = booked_flights.on_add(trip(flightRoute=None), item(), booked_flights.flight_route(flight()),
                                           FIRST_DAY)
    after = {"flightRoute": updates["flightRoute"]}
    assert booked_flights.on_remove(after, saved) == {"flightRoute": DELETE_FIELD}  # found again when next shown


def test_a_trip_flight_changed_since_is_left_as_it_is() -> None:
    saved = item(replacesFlight=True)
    changed = {"flightRoute": {"provider": "duffel", "flight": {"id": "JFK_LGA_X"}}, booked_flights.SUGGESTED: SUGGESTED}
    assert booked_flights.on_remove(changed, saved) == {booked_flights.SUGGESTED: DELETE_FIELD}
    assert booked_flights.on_remove(changed, item()) == {}


def test_a_booked_flight_is_shown_whatever_the_trips_airlines() -> None:
    route = booked_flights.flight_route(flight())
    assert route is not None
    shown = route.for_traveler([], ["Sound & Skyline Air"])
    assert shown.has_flight and shown.flight is not None and shown.flight.airline == "Sound & Skyline Air"
