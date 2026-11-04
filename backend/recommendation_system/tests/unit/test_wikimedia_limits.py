import asyncio

import httpx
import pytest

from app.errors import PlacesUnavailable
from recommendation_system.places import wikimedia
from recommendation_system.places.wikimedia import WikimediaClient


def _client(config, handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return WikimediaClient(http, config, "test-agent", retry_delay_s=0.0), http


def test_every_client_in_the_process_shares_one_limit_per_kind(config):
    async def go():
        assert wikimedia._shared_limit("wikipedia", 8) is wikimedia._shared_limit("wikipedia", 8)
        assert wikimedia._shared_limit("wikipedia", 8) is not wikimedia._shared_limit("wikidata", 3)
    asyncio.run(go())


def test_a_throttled_request_waits_as_long_as_wikimedia_asks_then_retries(config, monkeypatch):
    calls, waits = [], []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(wikimedia.asyncio, "sleep", no_sleep)

    def handler(request):
        calls.append(1)
        if len(calls) == 1:
            return httpx.Response(429, headers={"Retry-After": "2"}, text="slow down")
        return httpx.Response(200, json={"ok": True})

    async def go():
        client, http = _client(config, handler)
        try:
            return await client._get(wikimedia.WIKIDATA_API, {"action": "wbgetentities"})
        finally:
            await http.aclose()

    assert asyncio.run(go()) == {"ok": True}
    assert waits == [2.0] and len(calls) == 2


def test_a_long_retry_after_gives_the_search_up_instead_of_stalling_the_plan(config):
    def handler(request):
        return httpx.Response(429, headers={"Retry-After": "60"}, text="slow down")

    async def go():
        client, http = _client(config, handler)
        try:
            await client._get(wikimedia.WIKIDATA_API, {"action": "wbgetentities"})
        finally:
            await http.aclose()

    with pytest.raises(PlacesUnavailable):
        asyncio.run(go())


def test_place_detail_lookups_wait_out_a_short_throttle_and_count_against_the_same_limit(monkeypatch):
    waits, calls = [], []

    async def no_sleep(seconds):
        waits.append(seconds)

    monkeypatch.setattr(wikimedia.asyncio, "sleep", no_sleep)

    def handler(request):
        calls.append(1)
        return httpx.Response(429, headers={"Retry-After": "1"}) if len(calls) == 1 else httpx.Response(200, json={})

    async def go():
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            return await wikimedia.throttled_get(http, wikimedia.WIKIPEDIA_API.format(lang="en"), "wikipedia", 12)

    assert asyncio.run(go()).status_code == 200 and waits == [1.0] and len(calls) == 2
