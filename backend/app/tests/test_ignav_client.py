from __future__ import annotations

import httpx
import pytest

from app.services.flights.ignav import IgnavClient, IgnavError, parse_ignav_itineraries


def test_ignav_client_configuration():
    c_unconfigured = IgnavClient(api_key="")
    assert c_unconfigured.is_configured is False

    c_configured = IgnavClient(api_key="ignav_live_key123")
    assert c_configured.is_configured is True
    assert c_configured._headers()["X-Api-Key"] == "ignav_live_key123"


def test_parse_ignav_itineraries_structure():
    raw_itineraries = [
        {
            "ignav_id": "ignav_test_1",
            "price": {"amount": 650.0, "currency": "USD"},
            "outbound": {
                "carrier": "Delta Air Lines",
                "duration_minutes": 510,
                "segments": [
                    {
                        "marketing_carrier_code": "DL",
                        "flight_number": "101",
                        "operating_carrier_name": "Delta Air Lines",
                        "departure_airport": "JFK",
                        "arrival_airport": "LHR",
                        "departure_time_local": "2026-07-01T18:00:00",
                        "arrival_time_local": "2026-07-02T06:30:00",
                        "duration_minutes": 510,
                    }
                ],
            },
        },
        {
            "ignav_id": "ignav_test_2",
            "price": {"amount": 850.0, "currency": "USD"},
            "outbound": {
                "carrier": "British Airways",
                "duration_minutes": 500,
                "segments": [
                    {
                        "marketing_carrier_code": "BA",
                        "flight_number": "178",
                        "operating_carrier_name": "British Airways",
                        "departure_airport": "JFK",
                        "arrival_airport": "LHR",
                        "departure_time_local": "2026-07-01T20:00:00",
                        "arrival_time_local": "2026-07-02T08:20:00",
                        "duration_minutes": 500,
                    }
                ],
            },
        },
    ]

    options = parse_ignav_itineraries(raw_itineraries, "JFK", "LHR")
    assert len(options) == 2

    # Sorted by price ascending: Delta first ($650), then British Airways ($850)
    first = options[0]
    assert first.airline == "Delta Air Lines"
    assert first.flight_number == "DL 101"
    assert first.price_usd == 650.0
    assert first.price_formatted == "$650"
    assert first.stops == 0
    assert first.duration_text == "8h 30m"
    assert first.origin_airport.iata == "JFK"
    assert first.destination_airport.iata == "LHR"
    assert first.id == "ignav_test_1"  # the ignav_id, which Book looks a link up by
    assert first.booking_url is None  # Ignav has no page per itinerary
    assert first.provider == "ignav"

    # With preferred airline filter (British Airways)
    preferred_options = parse_ignav_itineraries(raw_itineraries, "JFK", "LHR", preferred_airline="British Airways")
    assert preferred_options[0].airline == "British Airways"


@pytest.mark.anyio
async def test_ignav_search_round_trip_success():
    mock_payload = {
        "origin": "SFO",
        "destination": "LHR",
        "itineraries": [
            {
                "ignav_id": "test_roundtrip",
                "price": {"amount": 720.0, "currency": "USD"},
                "outbound": {
                    "carrier": "United Airlines",
                    "duration_minutes": 620,
                    "segments": [
                        {
                            "marketing_carrier_code": "UA",
                            "flight_number": "901",
                            "operating_carrier_name": "United Airlines",
                            "departure_airport": "SFO",
                            "arrival_airport": "LHR",
                            "departure_time_local": "2026-08-10T14:00:00",
                            "arrival_time_local": "2026-08-11T08:20:00",
                            "duration_minutes": 620,
                        }
                    ],
                },
            }
        ],
    }

    async def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("/fares/round-trip")
        assert request.headers["x-api-key"] == "test_ignav_key"
        body = request.read().decode("utf-8")
        assert "SFO" in body
        assert "LHR" in body
        return httpx.Response(200, json=mock_payload)

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = IgnavClient(api_key="test_ignav_key", http_client=http_client)
        routes = await client.search_round_trip(
            origin="SFO",
            destination="LHR",
            departure_date="2026-08-10",
            return_date="2026-08-20",
        )
        assert len(routes) == 1
        assert routes[0].airline == "United Airlines"
        assert routes[0].price_usd == 720.0


@pytest.mark.anyio
async def test_ignav_rate_limiting_429():
    async def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": "Rate limit exceeded"})

    transport = httpx.MockTransport(handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = IgnavClient(api_key="test_ignav_key", http_client=http_client)
        with pytest.raises(IgnavError) as exc_info:
            await client.search_one_way(origin="JFK", destination="LAX", departure_date="2026-09-01")
        assert exc_info.value.status_code == 429


@pytest.mark.anyio
async def test_ignav_request_bodies_only_use_accepted_fields():
    # Ignav answers 400 invalid_request_body for fields it doesn't know (it rejected `direct_only`).
    seen: dict[str, dict] = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        import json
        seen[request.url.path] = json.loads(request.read())
        return httpx.Response(200, json={"itineraries": []})

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http_client:
        client = IgnavClient(api_key="k", http_client=http_client)
        await client.search_round_trip("sfo", "lhr", "2026-08-10", "2026-08-20")
        await client.search_one_way("sfo", "lhr", "2026-08-10")

    allowed = {"origin", "destination", "departure_date", "return_date", "cabin_class"}
    assert {p.rsplit("/fares/", 1)[1] for p in seen} == {"round-trip", "one-way"}
    for body in seen.values():
        assert set(body) <= allowed
