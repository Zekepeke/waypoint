"""One flight search tries at most MAX_PAIRS_PER_SEARCH airport pairs (the direct pair and the nearby-airport pairs
together), whichever providers are configured, so at most that many Ignav calls and Duffel offer searches. Both
providers are mocked (httpx.MockTransport) and find nothing, which is when a search tries the most pairs."""

from __future__ import annotations

import json
import logging
from typing import Iterator

import httpx
import pytest

from app.services.duffel.client import DuffelClient
from app.services.flights import airports
from app.services.flights.ignav import IgnavClient
from app.services.flights.service import MAX_PAIRS_PER_SEARCH, get_flight_route_2tier


@pytest.fixture(autouse=True)
def offline(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No Geoapify (nearby airports come from the built-in table) and no Firestore."""
    monkeypatch.delenv("GEOAPIFY_API_KEY", raising=False)
    monkeypatch.delenv("GEOAPIF_API_KEY", raising=False)
    monkeypatch.setattr(airports, "get_db_client", lambda: None)
    monkeypatch.setattr(airports, "_initialized", False)
    yield


class Providers:
    """Ignav and Duffel that find nothing (or, for `ignav_finds`, a flight on that route), counting their calls."""

    def __init__(self, ignav_finds: tuple[str, str] | None = None) -> None:
        self.ignav: list[tuple[str, str]] = []
        self.duffel: list[tuple[str, str]] = []
        self.ignav_finds = ignav_finds

    def ignav_handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        route = (body["origin"], body["destination"])
        self.ignav.append(route)
        if route == self.ignav_finds:
            return httpx.Response(200, json={"itineraries": [{
                "ignav_id": "ig-1", "price": {"amount": 510, "currency": "USD"},
                "outbound": {"carrier": "United", "duration_minutes": 480, "segments": [{
                    "departure_airport": route[0], "arrival_airport": route[1], "marketing_carrier_code": "UA",
                    "flight_number": "UA 958", "departure_time_local": "2027-03-01T18:00",
                    "arrival_time_local": "2027-03-02T08:00", "duration_minutes": 480}]},
            }]})
        return httpx.Response(200, json={"itineraries": []})

    def duffel_handler(self, request: httpx.Request) -> httpx.Response:
        if request.url.path != "/air/offer_requests":
            return httpx.Response(404)
        first = json.loads(request.content)["data"]["slices"][0]
        self.duffel.append((first["origin"], first["destination"]))
        return httpx.Response(201, json={"data": {"offers": []}})


async def search(providers: Providers, origin: str, destination: str, ignav_key: str = "ignav-test"):
    async with httpx.AsyncClient(transport=httpx.MockTransport(providers.ignav_handler)) as ignav_http, \
            httpx.AsyncClient(transport=httpx.MockTransport(providers.duffel_handler)) as duffel_http:
        return await get_flight_route_2tier(
            departure_city=origin, destination_city=destination,
            departure_date="2027-03-01", return_date="2027-03-08",
            ignav_client=IgnavClient(api_key=ignav_key, http_client=ignav_http),
            duffel_client=DuffelClient(api_token="duffel_test_key", http_client=duffel_http),
        )


@pytest.mark.anyio
async def test_a_search_that_finds_nothing_stops_at_the_pair_cap(caplog: pytest.LogCaptureFixture) -> None:
    providers = Providers()
    with caplog.at_level(logging.INFO, logger="app.services.flights.calls"):
        resp = await search(providers, "Chicago", "London")

    assert resp.has_flight is False
    # Each pair: one Ignav call, then Duffel when Ignav had nothing. No pair past the cap reaches either.
    assert len(providers.ignav) == MAX_PAIRS_PER_SEARCH
    assert providers.duffel == providers.ignav
    messages = [r.getMessage() for r in caplog.records]
    cap_lines = [m for m in messages if "pair_cap_reached" in m]
    assert len(cap_lines) == 1 and f"pairs={MAX_PAIRS_PER_SEARCH}" in cap_lines[0]
    assert any("search_call_cap_reached" in m for m in messages)


@pytest.mark.anyio
async def test_the_cap_holds_with_ignav_not_configured() -> None:
    providers = Providers()
    resp = await search(providers, "San Francisco", "Los Angeles", ignav_key="")

    assert resp.has_flight is False
    assert providers.ignav == []
    assert len(providers.duffel) == MAX_PAIRS_PER_SEARCH


@pytest.mark.anyio
async def test_a_search_with_fewer_pairs_than_the_cap_tries_them_all_and_logs_no_cap(
    caplog: pytest.LogCaptureFixture,
) -> None:
    providers = Providers()
    with caplog.at_level(logging.INFO, logger="app.services.flights.calls"):
        await search(providers, "Chicago", "Guatemala City")

    assert 0 < len(providers.ignav) < MAX_PAIRS_PER_SEARCH
    assert not any("cap_reached" in r.getMessage() for r in caplog.records)


@pytest.mark.anyio
async def test_a_flight_found_before_the_cap_ends_the_search_there() -> None:
    providers = Providers(ignav_finds=("CHI", "LON"))
    resp = await search(providers, "Chicago", "London")

    assert resp.has_flight and resp.provider == "ignav"
    assert providers.ignav == [("CHI", "LON")]
    assert providers.duffel == []


@pytest.mark.anyio
async def test_each_search_has_its_own_cap() -> None:
    providers = Providers()
    await search(providers, "Chicago", "London")
    await search(providers, "Chicago", "London")
    assert len(providers.ignav) == 2 * MAX_PAIRS_PER_SEARCH
    assert len(providers.duffel) == 2 * MAX_PAIRS_PER_SEARCH
