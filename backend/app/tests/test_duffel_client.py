from __future__ import annotations

import httpx
import pytest

from app.services.duffel import (
    DuffelAPIError,
    DuffelAuthenticationError,
    DuffelClient,
    DuffelRateLimitError,
)


def test_duffel_client_configuration():
    # Empty token
    client = DuffelClient(api_token="")
    assert not client.is_configured
    assert not client.is_test_mode

    # Test token
    test_client = DuffelClient(api_token="duffel_test_xyz123")
    assert test_client.is_configured
    assert test_client.is_test_mode

    # Live token
    live_client = DuffelClient(api_token="duffel_live_abc987")
    assert live_client.is_configured
    assert not live_client.is_test_mode


@pytest.mark.anyio
async def test_duffel_unconfigured_error():
    client = DuffelClient(api_token="")
    with pytest.raises(DuffelAuthenticationError, match="not configured"):
        await client.get("/air/airports")


@pytest.mark.anyio
async def test_duffel_get_success():
    mock_payload = {
        "data": [
            {"id": "arp_lhr_gb", "iata_code": "LHR", "name": "Heathrow Airport"}
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.duffel.com"
        assert request.url.path == "/air/airports"
        assert request.headers["authorization"] == "Bearer duffel_test_key"
        assert request.headers["duffel-version"] == "v2"
        assert request.url.params["limit"] == "1"
        return httpx.Response(200, json=mock_payload)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        data = await client.get("/air/airports", params={"limit": 1})
        assert "data" in data
        assert data["data"][0]["iata_code"] == "LHR"


@pytest.mark.anyio
async def test_duffel_post_success():
    request_body = {
        "data": {
            "slices": [{"origin": "ORD", "destination": "LHR", "departure_date": "2026-06-15"}],
            "passengers": [{"type": "adult"}],
        }
    }
    response_body = {"data": {"id": "orq_123", "offers": []}}

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.method == "POST"
        assert request.url.path == "/air/offer_requests"
        return httpx.Response(201, json=response_body)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        data = await client.post("/air/offer_requests", json=request_body)
        assert data["data"]["id"] == "orq_123"


@pytest.mark.anyio
async def test_duffel_auth_error_401():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(401, json={"errors": [{"message": "Invalid token"}]})

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_invalid", http_client=http_client)
        with pytest.raises(DuffelAuthenticationError):
            await client.get("/air/airports")


@pytest.mark.anyio
async def test_duffel_rate_limit_429():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"errors": [{"message": "Too many requests"}]})

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        with pytest.raises(DuffelRateLimitError):
            await client.get("/air/airports")


@pytest.mark.anyio
async def test_duffel_api_error_400():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={"errors": [{"title": "Bad Request", "message": "Departure date cannot be in the past"}]},
        )

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        client = DuffelClient(api_token="duffel_test_key", http_client=http_client)
        with pytest.raises(DuffelAPIError, match="Departure date cannot be in the past"):
            await client.post("/air/offer_requests", json={})


@pytest.mark.anyio
async def test_duffel_ping():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if "duffel_test_valid" in request.headers.get("authorization", ""):
            return httpx.Response(200, json={"data": [{"id": "arp_1"}]})
        return httpx.Response(401, json={"errors": []})

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as http_client:
        valid_client = DuffelClient(api_token="duffel_test_valid", http_client=http_client)
        assert await valid_client.ping() is True

        invalid_client = DuffelClient(api_token="duffel_test_bad", http_client=http_client)
        assert await invalid_client.ping() is False

    unconfigured = DuffelClient(api_token="")
    assert await unconfigured.ping() is False

