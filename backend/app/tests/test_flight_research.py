"""Searching a saved trip's flight again (GET /trips/{id}/flight-route?refresh=true, the planner's "Search flight
options"): a trip saved with no flight can get one, what's found is saved, and each search counts against the
caller's lookup limit. The flight search is mocked."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Iterator
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.config import get_settings
from app.firebase import get_db
from app.main import app
from app.rate_limit import places_window
from app.schemas.flights import AirportLocation, FlightRouteResponse, FlightRouteResult
from app.schemas.users import UserOut


def owner() -> UserOut:
    return UserOut(uid="uid-1", username="esequiel", email="uid-1@example.com", auth_provider="password",
                   photo_url=None, created_at=datetime.now(timezone.utc))


def gua_flight() -> FlightRouteResult:
    return FlightRouteResult(
        id="off_gua_1",
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.90),
        destination_airport=AirportLocation(iata="GUA", name="La Aurora", latitude=14.58, longitude=-90.53),
        airline="Avianca", flight_number="AV 581", price_usd=389.0, price_formatted="$389", duration_text="6h 40m",
        stops=1, is_live=True, provider="duffel",
    )


def guatemala_trip(flight_route: FlightRouteResponse) -> MagicMock:
    trip = MagicMock()
    trip.id = "trip-gua"
    trip.trip_type = "destination"
    trip.starting_city = "Chicago, IL, United States of America"
    trip.primary_destination = "Guatemala City, Guatemala Department, Guatemala"
    trip.start_date, trip.end_date = date(2027, 2, 10), date(2027, 2, 14)
    trip.flight_route = flight_route
    trip.trip_members = {"uid-1": MagicMock(role="owner")}
    trip.preferences.suggest_transport = True
    trip.preferences.preferred_airline = None
    trip.preferences.preferred_airlines = []
    trip.preferences.excluded_airlines = []
    return trip


NO_FLIGHT = FlightRouteResponse(has_flight=False, fallback_reason="No flights found")


@pytest.fixture
def api(request: pytest.FixtureRequest) -> Iterator[tuple[TestClient, MagicMock]]:
    """The API as the trip's owner, over a mock Firestore, with lookups limited to `limit` a minute."""
    limit = getattr(request, "param", 60)
    db = MagicMock()
    settings = get_settings().model_copy(update={"places_requests_per_minute": limit})
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner()
    app.dependency_overrides[get_settings] = lambda: settings
    places_window.reset()
    try:
        yield TestClient(app), db
    finally:
        app.dependency_overrides.clear()
        places_window.reset()


def test_searching_again_finds_and_saves_a_flight_for_a_trip_saved_without_one(api: tuple[TestClient, Any]) -> None:
    client, db = api
    saved: dict[str, Any] = {}

    def fake_mutate(db_: Any, trip_id: str, expected: Any, uid: str, apply: Any) -> int:
        saved.update(apply(None, None, {}))
        return 8

    search = AsyncMock(return_value=gua_flight())
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(NO_FLIGHT)), \
            patch("app.routers.trips.get_destination_flight_route", search), \
            patch("app.routers.trips.mutate_trip", side_effect=fake_mutate):
        res = client.get("/trips/trip-gua/flight-route?refresh=true")

    assert res.status_code == 200
    body = res.json()
    assert body["hasFlight"] is True
    assert body["flight"]["destinationAirport"]["iata"] == "GUA"
    assert body["tripVersion"] == 8
    assert search.await_args.kwargs["destination_city"].startswith("Guatemala City")
    assert saved["flightRoute"]["hasFlight"] is True
    assert saved["flightRoute"]["flight"]["id"] == "off_gua_1"


def test_a_search_that_finds_nothing_saves_that_answer(api: tuple[TestClient, Any]) -> None:
    client, db = api
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(NO_FLIGHT)), \
            patch("app.routers.trips.get_destination_flight_route", AsyncMock(return_value=None)):
        res = client.get("/trips/trip-gua/flight-route?refresh=true")

    assert res.status_code == 200
    assert res.json()["hasFlight"] is False
    stored = db.collection.return_value.document.return_value.set.call_args
    assert stored.args[0]["flightRoute"]["hasFlight"] is False
    assert stored.kwargs == {"merge": True}


def test_a_trip_that_has_a_flight_keeps_it_when_a_search_finds_none(api: tuple[TestClient, Any]) -> None:
    client, db = api
    has_one = FlightRouteResponse(has_flight=True, flight=gua_flight(), options=[gua_flight()], provider="duffel")
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(has_one)), \
            patch("app.routers.trips.get_destination_flight_route", AsyncMock(return_value=None)):
        res = client.get("/trips/trip-gua/flight-route?refresh=true")

    assert res.status_code == 200
    db.collection.return_value.document.return_value.set.assert_not_called()


@pytest.mark.parametrize("api", [1], indirect=True)
def test_searches_count_against_the_callers_lookup_limit(api: tuple[TestClient, Any]) -> None:
    client, db = api
    search = AsyncMock(return_value=None)
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(NO_FLIGHT)), \
            patch("app.routers.trips.get_destination_flight_route", search):
        first = client.get("/trips/trip-gua/flight-route?refresh=true")
        second = client.get("/trips/trip-gua/flight-route?refresh=true")

    assert first.status_code == 200
    assert second.status_code == 429
    assert second.json()["error"]["code"] == "RATE_LIMITED"
    assert search.await_count == 1  # the second never reached the providers


@pytest.mark.parametrize("api", [1], indirect=True)
def test_serving_the_saved_flight_is_not_a_search(api: tuple[TestClient, Any]) -> None:
    client, db = api
    has_one = FlightRouteResponse(has_flight=True, flight=gua_flight(), options=[gua_flight()], provider="duffel")
    search = AsyncMock(return_value=None)
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(has_one)), \
            patch("app.routers.trips.get_destination_flight_route", search):
        for _ in range(3):
            assert client.get("/trips/trip-gua/flight-route").status_code == 200
    search.assert_not_awaited()


@pytest.mark.parametrize("api", [1], indirect=True)
def test_the_route_preview_shares_the_trip_searchs_limit(api: tuple[TestClient, Any]) -> None:
    client, db = api
    app.dependency_overrides[dependencies.require_profile] = lambda: owner()
    search = AsyncMock(return_value=None)
    preview = {"origin": "Chicago", "destination": "Guatemala City", "departure_date": "2027-02-10"}
    with patch("app.dependencies.access.load_trip_for_role", return_value=guatemala_trip(NO_FLIGHT)), \
            patch("app.routers.trips.get_destination_flight_route", search):
        # Asking without the cities searches nothing, so it doesn't count.
        assert client.get("/trips/flight-route").status_code == 200
        assert client.get("/trips/flight-route", params=preview).status_code == 200
        limited = client.get("/trips/trip-gua/flight-route?refresh=true")

    assert limited.status_code == 429
    assert limited.json()["error"]["code"] == "RATE_LIMITED"
    assert search.await_count == 1
