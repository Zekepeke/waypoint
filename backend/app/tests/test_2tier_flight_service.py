from __future__ import annotations

import httpx
import pytest

from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from app.services.duffel.client import DuffelClient
from app.services.flights.ignav import IgnavClient
from app.services.flights.service import get_flight_route_2tier


@pytest.mark.anyio
async def test_2tier_ignav_primary_success():
    mock_ignav_res = {
        "itineraries": [
            {
                "ignav_id": "ignav_prime_1",
                "price": {"amount": 540.0, "currency": "USD"},
                "outbound": {
                    "carrier": "Air France",
                    "duration_minutes": 480,
                    "segments": [
                        {
                            "marketing_carrier_code": "AF",
                            "flight_number": "123",
                            "operating_carrier_name": "Air France",
                            "departure_airport": "JFK",
                            "arrival_airport": "CDG",
                            "departure_time_local": "2026-07-10T19:00:00",
                            "arrival_time_local": "2026-07-11T08:00:00",
                            "duration_minutes": 480,
                        }
                    ],
                },
            }
        ]
    }

    async def ignav_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/fares/round-trip")
        return httpx.Response(200, json=mock_ignav_res)

    transport = httpx.MockTransport(ignav_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        ignav = IgnavClient(api_key="test_key", http_client=http_client)
        duffel = DuffelClient(api_token="duffel_test_key")

        resp = await get_flight_route_2tier(
            departure_city="New York",
            destination_city="Paris",
            departure_date="2026-07-10",
            return_date="2026-07-20",
            ignav_client=ignav,
            duffel_client=duffel,
        )

        assert resp.has_flight is True
        assert resp.provider == "ignav"
        assert resp.flight is not None
        assert resp.flight.airline == "Air France"
        assert resp.flight.price_usd == 540.0
        assert len(resp.options) == 1


@pytest.mark.anyio
async def test_2tier_falls_back_to_duffel_when_ignav_rate_limited():
    # Ignav returns HTTP 429
    async def ignav_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "Rate limit exceeded"})

    # Duffel returns offer
    mock_duffel_res = {
        "data": {
            "offers": [
                {
                    "id": "duffel_fallback_offer",
                    "total_amount": "580.00",
                    "total_currency": "USD",
                    "owner": {"name": "American Airlines", "iata_code": "AA"},
                    "slices": [
                        {
                            "duration": "PT8H0M",
                            "segments": [
                                {
                                    "marketing_carrier": {"name": "American Airlines", "iata_code": "AA"},
                                    "marketing_carrier_flight_number": "44",
                                    "operating_carrier": {"name": "American Airlines"},
                                    "departing_at": "2026-07-10T17:00:00",
                                    "arriving_at": "2026-07-11T06:00:00",
                                    "duration": "PT8H0M",
                                    "origin": {"iata_code": "JFK", "name": "John F Kennedy Airport"},
                                    "destination": {"iata_code": "CDG", "name": "Charles de Gaulle Airport"},
                                }
                            ],
                        }
                    ],
                }
            ]
        }
    }

    async def duffel_handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/places/suggestions":
            return httpx.Response(200, json={"data": [{"iata_code": "JFK"}]})
        if request.url.path == "/air/offer_requests":
            return httpx.Response(201, json=mock_duffel_res)
        return httpx.Response(404)

    ignav_transport = httpx.MockTransport(ignav_handler)
    duffel_transport = httpx.MockTransport(duffel_handler)

    async with httpx.AsyncClient(transport=ignav_transport) as ignav_http:
        async with httpx.AsyncClient(transport=duffel_transport) as duffel_http:
            ignav = IgnavClient(api_key="test_key", http_client=ignav_http)
            duffel = DuffelClient(api_token="duffel_test_key", http_client=duffel_http)

            resp = await get_flight_route_2tier(
                departure_city="New York",
                destination_city="Paris",
                departure_date="2026-07-10",
                return_date="2026-07-20",
                ignav_client=ignav,
                duffel_client=duffel,
            )

            assert resp.has_flight is True
            assert resp.provider == "duffel"
            assert resp.flight is not None
            assert resp.flight.airline == "American Airlines"
            assert resp.flight.price_usd == 580.0


@pytest.mark.anyio
async def test_2tier_both_unconfigured_falls_back():
    ignav = IgnavClient(api_key="")
    duffel = DuffelClient(api_token="")

    resp = await get_flight_route_2tier(
        departure_city="Chicago",
        destination_city="London",
        departure_date="2026-07-10",
        ignav_client=ignav,
        duffel_client=duffel,
    )

    assert resp.has_flight is False
    assert resp.flight is None
    assert "falling back" in (resp.fallback_reason or "")
