from __future__ import annotations

from datetime import date, datetime, timezone
from unittest.mock import AsyncMock, MagicMock, patch

import httpx
import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from app.schemas.trips import TripOut, TripPreferencesOut
from app.schemas.users import UserOut
from app.services.duffel import (
    DuffelClient,
    get_destination_flight_route,
    resolve_city_iata,
)


def make_profile(uid: str = "uid-1", username: str = "dylan") -> UserOut:
    return UserOut(
        uid=uid,
        username=username,
        email=f"{uid}@example.com",
        auth_provider="password",
        photo_url=None,
        created_at=datetime.now(timezone.utc),
    )


@pytest.mark.anyio
async def test_resolve_city_iata_direct_code():
    client = DuffelClient(api_token="duffel_test_key")
    res = await resolve_city_iata("ORD", client=client)
    assert res == "ORD"

    res_lhr = await resolve_city_iata(" lhr ", client=client)
    assert res_lhr == "LHR"


@pytest.mark.anyio
async def test_resolve_city_iata_via_places_api():
    mock_suggestions = {
        "data": [
            {
                "type": "city",
                "iata_code": "CHI",
                "name": "Chicago",
            }
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/places/suggestions"
        return httpx.Response(200, json=mock_suggestions)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        iata = await resolve_city_iata("Chicago, IL", client=client)
        assert iata == "CHI"


@pytest.mark.anyio
async def test_get_destination_flight_route_unconfigured():
    client = DuffelClient(api_token="")
    res = await get_destination_flight_route(
        departure_city="Chicago",
        destination_city="London",
        client=client,
    )
    assert res is None


@pytest.mark.anyio
async def test_get_destination_flight_route_success():
    offer_response = {
        "data": {
            "id": "orq_1",
            "offers": [
                {
                    "id": "off_1",
                    "total_amount": "550.00",
                    "total_currency": "USD",
                    "owner": {"name": "British Airways", "iata_code": "BA"},
                    "slices": [
                        {
                            "id": "sli_1",
                            "duration": "PT8H30M",
                            "segments": [
                                {
                                    "id": "seg_1",
                                    "marketing_carrier": {"name": "British Airways"},
                                    "marketing_carrier_flight_number": "296",
                                    "operating_carrier": {"name": "British Airways"},
                                    "departing_at": "2026-06-15T18:00:00",
                                    "arriving_at": "2026-06-16T08:30:00",
                                    "duration": "PT8H30M",
                                    "origin": {
                                        "iata_code": "ORD",
                                        "name": "O'Hare International Airport",
                                        "latitude": 41.9742,
                                        "longitude": -87.9073,
                                    },
                                    "destination": {
                                        "iata_code": "LHR",
                                        "name": "London Heathrow Airport",
                                        "latitude": 51.4700,
                                        "longitude": -0.4543,
                                    },
                                }
                            ],
                        }
                    ],
                }
            ],
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/places/suggestions":
            query = request.url.params.get("query", "")
            code = "ORD" if "chicago" in query.lower() else "LHR"
            return httpx.Response(200, json={"data": [{"iata_code": code}]})
        if request.url.path == "/air/offer_requests":
            return httpx.Response(201, json=offer_response)
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        route = await get_destination_flight_route(
            departure_city="Chicago",
            destination_city="London",
            departure_date="2026-06-15",
            client=client,
        )

        assert route is not None
        assert route.origin_airport.iata == "ORD"
        assert route.destination_airport.iata == "LHR"
        assert route.airline == "British Airways"
        assert route.flight_number == "BA 296"
        assert route.price_usd == 550.0
        assert len(route.waypoints) == 2
        assert len(route.segments) == 1


def test_preview_flight_route_endpoint_fallback():
    client = TestClient(app)
    # Missing origin & destination should return hasFlight: false
    res = client.get("/trips/flight-route")
    assert res.status_code == 200
    data = res.json()
    assert data["hasFlight"] is False
    assert data["flight"] is None
    assert "missing" in data["fallbackReason"].lower()


def test_preview_flight_route_endpoint_with_mocked_service():
    client = TestClient(app)
    mock_result = FlightRouteResult(
        origin_airport=AirportLocation(iata="JFK", name="John F Kennedy", latitude=40.6413, longitude=-73.7781),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.0097, longitude=2.5479),
        airline="Air France",
        flight_number="AF007",
        duration_text="7h 15m",
        price_usd=620.0,
        price_formatted="$620",
        stops=0,
        waypoints=[
            {"lat": 40.6413, "lng": -73.7781},
            {"lat": 49.0097, "lng": 2.5479},
        ],
        segments=[],
    )

    with patch("app.routers.trips.get_destination_flight_route", new=AsyncMock(return_value=mock_result)):
        res = client.get(
            "/trips/flight-route",
            params={
                "origin": "New York",
                "destination": "Paris",
                "departure_date": "2026-07-01",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["hasFlight"] is True
        assert data["flight"]["airline"] == "Air France"
        assert data["flight"]["originAirport"]["iata"] == "JFK"
        assert data["flight"]["destinationAirport"]["iata"] == "CDG"


def test_trip_flight_route_road_trip_returns_fallback():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()

    mock_trip = MagicMock()
    mock_trip.trip_type = "road_trip"

    try:
        with patch("app.routers.trips.trips_service.get_trip", return_value=mock_trip):
            res = client.get("/trips/trip-road-1/flight-route")
            assert res.status_code == 200
            data = res.json()
            assert data["hasFlight"] is False
            assert "not a destination trip" in data["fallbackReason"]
    finally:
        app.dependency_overrides.clear()
