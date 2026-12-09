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


def test_preview_flight_route_endpoint_needs_a_signed_in_caller():
    # It spends provider quota, and nothing a guest sees calls it.
    assert TestClient(app).get("/trips/flight-route", params={"origin": "Chicago", "destination": "Paris"}).status_code == 401


def test_preview_flight_route_endpoint_fallback():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    try:
        # Missing origin & destination should return hasFlight: false
        res = client.get("/trips/flight-route")
    finally:
        app.dependency_overrides.clear()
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

    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    with patch("app.routers.trips.get_destination_flight_route", new=AsyncMock(return_value=mock_result)):
        res = client.get(
            "/trips/flight-route",
            params={
                "origin": "New York",
                "destination": "Paris",
                "departure_date": "2026-07-01",
            },
        )
        app.dependency_overrides.clear()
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
    mock_trip.id = "trip-road-1"
    mock_trip.trip_type = "road_trip"

    try:
        with patch("app.dependencies.access.load_trip_for_role", return_value=mock_trip):
            res = client.get("/trips/trip-road-1/flight-route")
            assert res.status_code == 200
            data = res.json()
            assert data["hasFlight"] is False
            assert "not a destination trip" in data["fallbackReason"]
    finally:
        app.dependency_overrides.clear()


def test_trip_flight_route_cached_in_trip_plan():
    client = TestClient(app)
    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "flightRoute": {
            "hasFlight": True,
            "flight": {
                "originAirport": {"iata": "ORD", "name": "O'Hare International Airport", "latitude": 41.9742, "longitude": -87.9073},
                "destinationAirport": {"iata": "CDG", "name": "Charles de Gaulle Airport", "latitude": 49.0097, "longitude": 2.5479},
                "airline": "United Airlines",
                "flightNumber": "UA987",
                "durationText": "8h 10m",
                "stops": 0,
                "priceUsd": 750.0,
                "priceFormatted": "$750",
                "bookingUrl": "https://ignav.com/book/cached-id",
                "provider": "ignav",
            },
            "options": [
                {
                    "originAirport": {"iata": "ORD", "name": "O'Hare International Airport", "latitude": 41.9742, "longitude": -87.9073},
                    "destinationAirport": {"iata": "CDG", "name": "Charles de Gaulle Airport", "latitude": 49.0097, "longitude": 2.5479},
                    "airline": "United Airlines",
                    "flightNumber": "UA987",
                    "durationText": "8h 10m",
                    "stops": 0,
                    "priceUsd": 750.0,
                    "priceFormatted": "$750",
                    "bookingUrl": "https://ignav.com/book/cached-id",
                    "provider": "ignav",
                }
            ],
            "additionalSuggestions": [],
            "provider": "ignav",
        }
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc

    mock_trip = MagicMock()
    mock_trip.id = "trip-dest-1"
    mock_trip.trip_type = "destination"
    mock_trip.starting_city = "Chicago"
    mock_trip.ending_city = "Paris"
    mock_trip.trip_members = {"uid-1": MagicMock(role="owner")}  # a member: sees the real flight

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile("uid-1")
    try:
        with patch("app.dependencies.access.load_trip_for_role", return_value=mock_trip):
            with patch("app.routers.trips.get_destination_flight_route") as mock_fetch:
                res = client.get("/trips/trip-dest-1/flight-route")
                assert res.status_code == 200
                data = res.json()
                assert data["hasFlight"] is True
                assert data["flight"]["airline"] == "United Airlines"
                # A made-up ignav.com/book/ URL saved by older searches is dropped on read.
                assert data["flight"]["bookingUrl"] is None
                assert data["options"][0]["bookingUrl"] is None
                # Crucial: verify external API was NOT called because flight was in trip plan!
                mock_fetch.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_trip_flight_route_refresh_and_select_option():
    client = TestClient(app)
    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True

    # Existing stored plan with 2 options
    plan_data = {
        "flightRoute": {
            "hasFlight": True,
            "flight": {
                "originAirport": {"iata": "ORD", "name": "O'Hare", "latitude": 41.9742, "longitude": -87.9073},
                "destinationAirport": {"iata": "LHR", "name": "Heathrow", "latitude": 51.4700, "longitude": -0.4543},
                "airline": "Option 1 Airline",
                "flightNumber": "OP1",
                "durationText": "8h",
                "stops": 0,
                "priceUsd": 600.0,
                "priceFormatted": "$600",
                "provider": "ignav",
            },
            "options": [
                {
                    "originAirport": {"iata": "ORD", "name": "O'Hare", "latitude": 41.9742, "longitude": -87.9073},
                    "destinationAirport": {"iata": "LHR", "name": "Heathrow", "latitude": 51.4700, "longitude": -0.4543},
                    "airline": "Option 1 Airline",
                    "flightNumber": "OP1",
                    "durationText": "8h",
                    "stops": 0,
                    "priceUsd": 600.0,
                    "priceFormatted": "$600",
                    "provider": "ignav",
                },
                {
                    "originAirport": {"iata": "ORD", "name": "O'Hare", "latitude": 41.9742, "longitude": -87.9073},
                    "destinationAirport": {"iata": "LHR", "name": "Heathrow", "latitude": 51.4700, "longitude": -0.4543},
                    "airline": "Option 2 Airline",
                    "flightNumber": "OP2",
                    "durationText": "7h 45m",
                    "stops": 0,
                    "priceUsd": 650.0,
                    "priceFormatted": "$650",
                    "provider": "ignav",
                },
            ],
            "additionalSuggestions": [],
            "provider": "ignav",
        }
    }
    mock_doc.to_dict.return_value = plan_data
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc

    mock_trip = MagicMock()
    mock_trip.id = "trip-dest-1"
    mock_trip.trip_type = "destination"

    def fake_mutate(db, trip_id, expected_version, updated_by, apply):
        assert (trip_id, expected_version) == ("trip-dest-1", 4)
        apply(None, None, plan_data)
        return 5

    app.dependency_overrides[get_db] = lambda: mock_db
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    try:
        with patch("app.dependencies.access.load_trip_for_role", return_value=mock_trip) as load:
            with patch("app.routers.trips.mutate_trip", side_effect=fake_mutate):
                # Select option index 1
                res = client.put("/trips/trip-dest-1/flight-route/select?expectedVersion=4", json={"optionIndex": 1})
                assert res.status_code == 200
                data = res.json()
                assert data["flight"]["airline"] == "Option 2 Airline"
                assert data["flight"]["flightNumber"] == "OP2"
                assert data["tripVersion"] == 5
                # Selecting changes the plan, so it needs an editor.
                assert load.call_args.args[-1] == "editor"

                # And it is refused without the version the editor saw.
                missing = client.put("/trips/trip-dest-1/flight-route/select", json={"optionIndex": 1})
                assert missing.status_code == 400
    finally:
        app.dependency_overrides.clear()


def test_airport_locations_return_actual_airport_coordinates():
    from app.services.flights.airports import get_airport_location

    ord_loc = get_airport_location("ORD")
    assert ord_loc.iata == "ORD"
    assert round(ord_loc.latitude, 2) == 41.97  # O'Hare terminal/runway lat (not downtown Loop 41.87)
    assert round(ord_loc.longitude, 2) == -87.91

    jfk_loc = get_airport_location("JFK")
    assert jfk_loc.iata == "JFK"
    assert round(jfk_loc.latitude, 2) == 40.64  # JFK airport lat (not downtown 40.71)
    assert round(jfk_loc.longitude, 2) == -73.78

    cdg_loc = get_airport_location("CDG")
    assert cdg_loc.iata == "CDG"
    assert round(cdg_loc.latitude, 2) == 49.01  # CDG Roissy lat (not Paris center 48.85)
    assert round(cdg_loc.longitude, 2) == 2.55


@pytest.mark.anyio
async def test_create_trip_presearches_flight_and_stores_in_trip():
    from datetime import date
    from unittest.mock import AsyncMock, MagicMock, patch
    from app.schemas.trips import TripCreate
    from app.schemas.users import UserOut
    from app.services import trips as trips_service
    from app.schemas.flights import AirportLocation, FlightRouteResult

    payload = TripCreate(
        name="Paris Summer Vacation",
        trip_type="destination",
        primary_destination="Paris, France",
        starting_city="Chicago, IL",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 10),
        preferences={"budget": 3000, "suggest_transport": True},
    )
    user = make_profile(uid="u123", username="testuser")
    mock_db = MagicMock()

    mock_flight = FlightRouteResult(
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.91),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.01, longitude=2.55),
        airline="Air France",
        flight_number="AF123",
        duration_text="8h 20m",
        stops=0,
        price_usd=850.0,
        price_formatted="$850",
        provider="ignav",
        is_live=True,
    )

    with patch("app.services.duffel.get_destination_flight_route", new=AsyncMock(return_value=mock_flight)):
        with patch("app.repositories.trips.create_trip") as mock_repo_create:
            mock_repo_create.return_value = MagicMock()
            await trips_service.create_trip(mock_db, caller=user, payload=payload)
            # Verify payload now has flight_route populated
            assert payload.flight_route is not None
            assert payload.flight_route.has_flight is True
            assert payload.flight_route.flight.airline == "Air France"
            assert payload.flight_route.flight.price_usd == 850.0
            # Verify repository received payload with flight_route
            mock_repo_create.assert_called_once()
            called_payload = mock_repo_create.call_args[1]["payload"]
            assert called_payload.flight_route.has_flight is True


@pytest.mark.anyio
async def test_create_trip_repository_serialization_with_flight_options():
    """Verify trips_repo.create_trip serializes flightRoute without circular reference errors."""
    from app.repositories import trips as trips_repo
    from app.schemas.flights import AirportLocation, FlightRouteResponse, FlightRouteResult
    from app.schemas.trips import TripCreate

    payload = TripCreate(
        name="Paris Summer Vacation",
        trip_type="destination",
        starting_city="Chicago",
        primary_destination="Paris",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 10),
        preferences={"budget": 3000, "suggest_transport": True},
    )
    user = make_profile(uid="u123", username="testuser")

    f1 = FlightRouteResult(
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.91),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.01, longitude=2.55),
        airline="Air France",
        flight_number="AF123",
        duration_text="8h 20m",
        stops=0,
        price_usd=850.0,
        price_formatted="$850",
        provider="ignav",
        is_live=True,
    )
    f2 = FlightRouteResult(
        origin_airport=AirportLocation(iata="MDW", name="Midway", latitude=41.78, longitude=-87.75),
        destination_airport=AirportLocation(iata="ORY", name="Orly", latitude=48.72, longitude=2.36),
        airline="Delta Air Lines",
        flight_number="DL456",
        duration_text="9h 10m",
        stops=1,
        price_usd=780.0,
        price_formatted="$780",
        provider="duffel",
        is_live=True,
    )

    payload.flight_route = FlightRouteResponse(
        has_flight=True,
        flight=f1,
        options=[f1, f2],
        additional_suggestions=[f2],
        provider="ignav",
    )

    mock_db = MagicMock()
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-test-123"
    mock_db.collection.return_value.document.return_value = mock_trip_ref

    trip = trips_repo.create_trip(mock_db, caller=user, payload=payload)
    assert trip is not None
    mock_batch.commit.assert_called_once()

    # Find the set call on trip_ref
    saved_trip_data = None
    for call in mock_batch.set.call_args_list:
        args = call[0]
        if isinstance(args[1], dict) and "flightRoute" in args[1]:
            saved_trip_data = args[1]
            break

    assert saved_trip_data is not None
    fr = saved_trip_data["flightRoute"]
    assert fr["hasFlight"] is True
    assert fr["flight"]["airline"] == "Air France"
    assert len(fr["options"]) == 2
    assert fr["options"][1]["airline"] == "Delta Air Lines"
    assert len(fr["additionalSuggestions"]) == 1


def test_budget_uses_real_flight_cost():
    from recommendation_system.budget.transport import transport_cost
    from recommendation_system.config import get_recommender_config
    from recommendation_system.domain import LatLng, ResolvedStop, SearchPool
    from recommendation_system.schemas import GenerateRequest, StopInput

    config = get_recommender_config()
    req = GenerateRequest(
        trip_type="destination",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 10),
        stops=[StopInput(place_id="dest_1", name="Paris")],
        departure=StopInput(place_id="dep_1", name="Chicago"),
        real_flight_cost_usd=850.0,
    )
    pool = SearchPool(
        stops=[ResolvedStop(index=0, query="Paris", name="Paris", place_id="dest_1", location=LatLng(lat=48.85, lng=2.35), radius_km=5, country_code="fr")],
        legs=[],
        candidates=[],
    )
    departure = ResolvedStop(index=-1, query="Chicago", name="Chicago", place_id="dep_1", location=LatLng(lat=41.88, lng=-87.63), radius_km=5, country_code="us")

    cost = transport_cost(req, pool, departure, config)
    assert cost.kind == "flight"
    assert cost.usd == 850.0  # Uses real flight fare ($850) instead of distance formula ($1,000+)
    assert "Real flight price" in cost.note


@pytest.mark.anyio
async def test_resolve_city_iata_skips_seaplanes():
    from app.services.flights.airports import is_public_commercial_airport

    assert is_public_commercial_airport("O'Hare International Airport", "ORD") is True
    assert is_public_commercial_airport("Vancouver Harbour Water Airport", "CXH") is False
    assert is_public_commercial_airport("Seattle Lake Union SPB", "LKE") is False
    assert is_public_commercial_airport("Manhattan Downtown Heliport", "JRB") is False

    mock_suggestions = {
        "data": [
            {
                "type": "airport",
                "iata_code": "CXH",
                "name": "Vancouver Coal Harbour Seaplane Base",
            },
            {
                "type": "airport",
                "iata_code": "YVR",
                "name": "Vancouver International Airport",
            },
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=mock_suggestions)

    transport = httpx.MockTransport(mock_handler)
    http_client = httpx.AsyncClient(transport=transport, base_url="https://api.duffel.com")
    client = DuffelClient(api_token="duffel_test_key", http_client=http_client)

    res = await resolve_city_iata("Vancouver Island New City Test", client=client)
    assert res == "YVR"  # Skipped CXH seaplane base, picked public YVR


@pytest.mark.anyio
async def test_seaplane_is_not_used_as_default_flight():
    from app.services.flights.duffel_provider import is_seaplane_flight, parse_duffel_offers

    seaplane_offer = {
        "slices": [
            {
                "segments": [
                    {
                        "origin": {"iata_code": "CXH", "name": "Vancouver Harbour Seaplane Base"},
                        "destination": {"iata_code": "YWH", "name": "Victoria Inner Harbour"},
                        "operating_carrier": {"name": "Harbour Air", "iata_code": "HA"},
                        "operating_carrier_flight_number": "101",
                    }
                ]
            }
        ],
        "total_amount": "120.00",
        "total_currency": "USD",
    }
    public_offer = {
        "slices": [
            {
                "segments": [
                    {
                        "origin": {"iata_code": "YVR", "name": "Vancouver International Airport"},
                        "destination": {"iata_code": "YYJ", "name": "Victoria International Airport"},
                        "operating_carrier": {"name": "Air Canada", "iata_code": "AC"},
                        "operating_carrier_flight_number": "202",
                    }
                ]
            }
        ],
        "total_amount": "150.00",
        "total_currency": "USD",
    }

    results = parse_duffel_offers([seaplane_offer, public_offer], "Vancouver", "Victoria")
    assert len(results) == 2
    # Even though seaplane offer was cheaper ($120 vs $150), public airport flight is default (first)
    assert is_seaplane_flight(results[1]) is True
    assert is_seaplane_flight(results[0]) is False
    assert results[0].origin_airport.iata == "YVR"
    assert results[0].airline == "Air Canada"


def test_a_round_trip_keeps_the_way_home_with_its_times():
    from app.services.flights.duffel_provider import parse_duffel_offers

    def seg(a: str, b: str, out: str, back: str, number: str) -> dict:
        return {"origin": {"iata_code": a, "name": a}, "destination": {"iata_code": b, "name": b},
                "operating_carrier": {"name": "Aer Lingus", "iata_code": "EI"},
                "operating_carrier_flight_number": number, "departing_at": out, "arriving_at": back}

    offer = {
        "slices": [
            {"segments": [seg("IND", "DUB", "2026-06-01T20:40:00", "2026-06-02T08:55:00", "82"),
                          seg("DUB", "BCN", "2026-06-02T16:50:00", "2026-06-02T20:30:00", "564")]},
            {"segments": [seg("BCN", "DUB", "2026-06-08T10:15:00", "2026-06-08T12:00:00", "565"),
                          seg("DUB", "IND", "2026-06-08T15:30:00", "2026-06-08T18:45:00", "83")]},
        ],
        "total_amount": "900.00",
        "total_currency": "USD",
    }
    [flight] = parse_duffel_offers([offer], "Indianapolis", "Barcelona")
    assert [s.destination.iata for s in flight.segments] == ["DUB", "BCN"]
    assert flight.destination_airport.iata == "BCN"  # the way there is still the flight's own route
    assert [(s.origin.iata, s.departing_at) for s in flight.return_segments] == [
        ("BCN", "2026-06-08T10:15:00"), ("DUB", "2026-06-08T15:30:00")]


def test_a_one_way_search_has_no_way_home():
    from app.services.flights.duffel_provider import parse_duffel_offers

    offer = {"slices": [{"segments": [{"origin": {"iata_code": "SYD"}, "destination": {"iata_code": "BNE"},
                                       "operating_carrier": {"name": "Qantas", "iata_code": "QF"},
                                       "operating_carrier_flight_number": "500"}]}],
             "total_amount": "120.00", "total_currency": "USD"}
    assert parse_duffel_offers([offer], "Sydney", "Brisbane")[0].return_segments == []


def test_deduplicate_flights_based_on_flight_id():
    from app.services.flights.service import deduplicate_flight_options
    f1 = FlightRouteResult(
        id="FLIGHT-123",
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.91),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.01, longitude=2.55),
        airline="Air France",
        flight_number="AF123",
        duration_text="8h 20m",
        stops=0,
        price_usd=850.0,
    )
    # Duplicate with same flight id (even with slightly different price/formatting)
    f1_dup = FlightRouteResult(
        id="FLIGHT-123",
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.91),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.01, longitude=2.55),
        airline="Air France",
        flight_number="AF123",
        duration_text="8h 20m",
        stops=0,
        price_usd=890.0,
    )
    # Different flight
    f2 = FlightRouteResult(
        id="FLIGHT-456",
        origin_airport=AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.91),
        destination_airport=AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.01, longitude=2.55),
        airline="United Airlines",
        flight_number="UA456",
        duration_text="8h 30m",
        stops=0,
        price_usd=820.0,
    )
    deduped = deduplicate_flight_options([f1, f1_dup, f2])
    assert len(deduped) == 2
    assert deduped[0].id == "FLIGHT-123"
    assert deduped[1].id == "FLIGHT-456"


def test_a_busy_route_keeps_the_cheapest_flights_and_one_of_each_other_airline():
    """Washington to London can return hundreds of offers, and every option kept is stored in the trip's document
    (1 MiB at most): a search keeps the cheapest, plus the cheapest of each airline beyond them."""
    from app.schemas.flights import AirportLocation, FlightRouteResult
    from app.services.flights.service import MAX_CHEAPEST, MAX_OPTIONS, keep_best_options

    airport = AirportLocation(iata="IAD", name="Dulles", latitude=38.95, longitude=-77.45)

    def offer(i, airline):
        return FlightRouteResult(id=f"off_{i}", origin_airport=airport, destination_airport=airport, airline=airline,
                                 flight_number=str(i), price_usd=500.0 + i, duration_text="7h", stops=0)

    offers = [offer(i, "British Airways") for i in range(300)] + [offer(300 + i, f"Airline {i}") for i in range(30)]
    kept = keep_best_options(offers)
    assert len(kept) == MAX_OPTIONS and kept[:MAX_CHEAPEST] == offers[:MAX_CHEAPEST]
    assert {o.airline for o in kept[MAX_CHEAPEST:]} == {f"Airline {i}" for i in range(MAX_OPTIONS - MAX_CHEAPEST)}
    assert keep_best_options(offers[:10]) == offers[:10]  # a short list is kept whole
