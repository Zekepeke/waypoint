"""A multi-city route where some hop had no flight found: Waypoint estimates that hop, and the route says it's an
estimate (not live, provider "estimate", no airline of its own) instead of passing for a Duffel fare. The flight
search itself is mocked."""

from __future__ import annotations

from typing import Any, Optional
from unittest.mock import patch

import pytest

from app.schemas.flights import ESTIMATED_AIRLINE, AirportLocation, FlightRouteResult, FlightSegment
from app.services import trip_costs
from app.services.duffel import flights as duffel_flights


def live_flight(origin: str, destination: str, price: Optional[float] = 420.0) -> FlightRouteResult:
    o = AirportLocation(iata=origin, name=f"{origin} Airport", latitude=41.97, longitude=-87.90)
    d = AirportLocation(iata=destination, name=f"{destination} Airport", latitude=43.66, longitude=7.21)
    return FlightRouteResult(
        id=f"live-{origin}-{destination}", origin_airport=o, destination_airport=d, airline="Air France",
        flight_number="AF 123", price_usd=price, duration_text="9h", stops=0,
        segments=[FlightSegment(origin=o, destination=d, airline="Air France", flight_number="AF 123",
                                departing_at="2027-07-01T17:00:00", arriving_at="2027-07-02T08:00:00", duration="9h")],
        is_live=True, provider="duffel",
    )


def search_finding(found: dict[tuple[str, str], FlightRouteResult]):
    async def fake(departure_city: str, destination_city: str, **_: Any) -> Optional[FlightRouteResult]:
        return found.get((departure_city, destination_city))
    return fake


@pytest.mark.anyio
async def test_a_route_with_an_estimated_hop_is_marked_as_an_estimate() -> None:
    found = {("Chicago", "Nice"): live_flight("ORD", "NCE"), ("Paris", "Chicago"): live_flight("CDG", "ORD")}
    with patch.object(duffel_flights, "get_destination_flight_route", side_effect=search_finding(found)):
        route = await duffel_flights.get_multi_destination_flight_route(
            "Chicago", ["Nice", "Paris"], "2027-07-01", "2027-07-10", preferred_airline="Delta")

    assert route is not None
    assert route.estimated is True
    assert route.is_live is False
    assert route.provider == "estimate"
    # Not dressed as the traveler's preferred airline, nor as a made-up one.
    assert route.airline != "Delta"
    estimated_legs = [s for s in route.segments if s.airline == ESTIMATED_AIRLINE]
    assert [(s.origin.iata, s.destination.iata) for s in estimated_legs] == [("NCE", "PAR")]
    assert all(s.flight_number == "" for s in estimated_legs)
    assert all("Waypoint" not in s.airline and not s.flight_number.startswith("WP") for s in route.segments)
    # An estimate is not a fare: the budget doesn't count it as one.
    assert trip_costs.fare_of(route) is None


@pytest.mark.anyio
async def test_a_route_with_every_hop_found_is_live() -> None:
    found = {("Chicago", "Nice"): live_flight("ORD", "NCE"), ("Nice", "Paris"): live_flight("NCE", "CDG"),
             ("Paris", "Chicago"): live_flight("CDG", "ORD")}
    with patch.object(duffel_flights, "get_destination_flight_route", side_effect=search_finding(found)):
        route = await duffel_flights.get_multi_destination_flight_route(
            "Chicago", ["Nice", "Paris"], "2027-07-01", "2027-07-10")

    assert route is not None
    assert (route.estimated, route.is_live, route.provider) == (False, True, "duffel")
    assert route.price_usd == pytest.approx(1260.0)
    assert trip_costs.fare_of(route) == pytest.approx(1260.0)


@pytest.mark.anyio
async def test_a_found_flight_without_a_fare_makes_the_route_an_estimate() -> None:
    found = {("Chicago", "Nice"): live_flight("ORD", "NCE", price=None), ("Nice", "Paris"): live_flight("NCE", "CDG"),
             ("Paris", "Chicago"): live_flight("CDG", "ORD")}
    with patch.object(duffel_flights, "get_destination_flight_route", side_effect=search_finding(found)):
        route = await duffel_flights.get_multi_destination_flight_route(
            "Chicago", ["Nice", "Paris"], "2027-07-01", "2027-07-10")

    assert route is not None and route.estimated and route.provider == "estimate"


@pytest.mark.anyio
async def test_a_hop_between_cities_with_no_known_airport_is_left_out_not_drawn_between_stand_ins() -> None:
    async def no_code(city: str, client: Any = None) -> Optional[str]:
        return None if city == "Atlantis" else {"Chicago": "CHI", "Nice": "NCE"}.get(city)

    found = {("Chicago", "Nice"): live_flight("ORD", "NCE")}
    with patch.object(duffel_flights, "get_destination_flight_route", side_effect=search_finding(found)), \
            patch.object(duffel_flights, "resolve_city_iata", side_effect=no_code):
        route = await duffel_flights.get_multi_destination_flight_route(
            "Chicago", ["Nice", "Atlantis"], "2027-07-01", "2027-07-10")

    assert route is not None and route.estimated
    airports = {s.origin.iata for s in route.segments} | {s.destination.iata for s in route.segments}
    assert "CDG" not in airports  # the old stand-in for a destination with no airport


def test_a_route_saved_before_estimates_were_marked_is_read_as_one() -> None:
    saved: dict[str, Any] = {
        "originAirport": {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.90},
        "destinationAirport": {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.90},
        "airline": "Delta", "flightNumber": "WP200 / DL 10", "priceUsd": 980.0, "priceFormatted": "$980",
        "durationText": "12h", "stops": 1, "isLive": True, "provider": "duffel",
        "segments": [
            {"origin": {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.90},
             "destination": {"iata": "GUA", "name": "La Aurora", "latitude": 14.58, "longitude": -90.53},
             "airline": "Waypoint Air", "flightNumber": "WP200", "departingAt": "2027-07-01T10:00:00Z",
             "arrivingAt": "2027-07-01T15:00:00Z", "duration": "5h"},
            {"origin": {"iata": "GUA", "name": "La Aurora", "latitude": 14.58, "longitude": -90.53},
             "destination": {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.90},
             "airline": "Delta", "flightNumber": "DL 10", "departingAt": "2027-07-08T10:00:00Z",
             "arrivingAt": "2027-07-08T15:00:00Z", "duration": "5h"},
        ],
    }
    route = FlightRouteResult.model_validate(saved)
    assert (route.estimated, route.is_live, route.provider) == (True, False, "estimate")

    real = FlightRouteResult.model_validate({**saved, "segments": saved["segments"][1:]})
    assert (real.estimated, real.is_live, real.provider) == (False, True, "duffel")
