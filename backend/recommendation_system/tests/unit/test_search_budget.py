"""Fewer credits a trip, and searches that keep within Geoapify's free plan (search/common.py, places/pacing.py):
a budget of place searches shared out between a trip's stops, the rest thinned along the route; requests spaced
under the plan's rate, with a deadline that allows for it; and a service that isn't connecting skipped for a while
rather than waited on, search after search."""

from __future__ import annotations

import asyncio

import httpx
import pytest

from app.errors import PlacesUnavailable
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng, SearchArea
from recommendation_system.places import geoapify, pacing
from recommendation_system.places.geoapify import GeoapifyClient
from recommendation_system.search.common import paced_deadline, stop_bubble_budget, within_search_budget

HERE = LatLng(53.48, -2.24)


@pytest.fixture
def config():
    return get_recommender_config()


def _areas(stop_bubbles: dict[str, int], route: int = 0, landmarks: int = 0) -> list[SearchArea]:
    areas = [SearchArea(HERE, 2.0, ["restaurant"], f"stop:{i}", f"{name} bubble {b}", b)
             for i, (name, count) in enumerate(stop_bubbles.items()) for b in range(count)]
    areas += [SearchArea(HERE, 20.0, ["restaurant"], "route", f"route km {k * 50} meals") for k in range(route)]
    areas += [SearchArea(HERE, 10.0, [], "route", f"landmarks {k}", landmarks=True) for k in range(landmarks)]
    return areas


# --- How many searches a trip makes ---

def test_a_trip_with_few_stops_searches_each_as_fully_as_before(config):
    assert stop_bubble_budget(1, config) == config.search.max_bubbles_per_stop
    assert stop_bubble_budget(3, config) == config.search.max_bubbles_per_stop


def test_a_trip_with_many_stops_searches_each_more_lightly_but_never_too_little(config):
    many = stop_bubble_budget(10, config)
    assert many < config.search.max_bubbles_per_stop
    assert many * 10 <= config.search.max_place_searches
    assert stop_bubble_budget(60, config) == config.search.min_bubbles_per_stop


def test_a_road_trips_stops_leave_room_for_the_road(config):
    shared = stop_bubble_budget(6, config, config.search.stop_search_share)
    assert shared * 6 <= config.search.max_place_searches * config.search.stop_search_share


def test_within_the_budget_nothing_is_dropped(config):
    areas = _areas({"Liverpool": 4, "Manchester": 4}, route=5, landmarks=6)
    assert within_search_budget(areas, config) == areas


def test_over_it_the_stops_are_kept_and_the_route_thinned_evenly(config):
    cap = config.search.max_place_searches
    areas = _areas({"Liverpool": 8, "Manchester": 8}, route=60, landmarks=12)
    kept = within_search_budget(areas, config)
    category = [a for a in kept if not a.landmarks]
    assert len(category) == cap
    assert sum(a.segment.startswith("stop") for a in category) == 16  # every bubble of the traveler's own stops
    route = [int(a.label.split()[2]) for a in category if a.segment == "route"]
    assert route[0] == 0 and route[-1] > 2000  # the whole road still covered, start to end, more widely spaced
    assert sum(a.landmarks for a in kept) == 12  # Wikipedia's landmark searches cost no credits: all kept


def test_stops_alone_over_the_budget_keep_each_ones_first_bubbles(config):
    cap = config.search.max_place_searches
    stops = {f"Stop{i}": 5 for i in range(cap // 2)}  # half the cap's stops, five bubbles each
    kept = [a for a in within_search_budget(_areas(stops, route=10), config) if not a.landmarks]
    assert len(kept) == cap
    assert {a.label for a in kept if a.label.endswith("bubble 0")} == {f"Stop{i} bubble 0" for i in range(cap // 2)}
    assert all(a.segment.startswith("stop") for a in kept)


# --- The deadline, for requests sent at the paced rate ---

def test_the_deadline_allows_for_sending_every_search_at_the_paced_rate(config):
    s = config.search
    assert paced_deadline(_areas({"Lisbon": 3}), s.deadline_s, config) == s.deadline_s  # a few: as before
    many = paced_deadline(_areas({"A": 8, "B": 8}, route=10), s.deadline_s, config)
    assert many == pytest.approx(26 / s.geoapify_requests_per_second + 2.0)
    assert paced_deadline(_areas({"A": 8}, route=200), s.deadline_s, config) == s.max_deadline_s  # never past it
    assert paced_deadline(_areas({}, landmarks=50), s.deadline_s, config) == s.deadline_s  # landmarks aren't paced


# --- Pacing and skipping a service that isn't connecting ---

def test_requests_that_start_together_are_spaced_under_the_rate(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pacing.time, "monotonic", lambda: clock[0])
    pacer = pacing.Pacer(4.0)
    assert [pacer.delay() for _ in range(4)] == [0.0, 0.25, 0.5, 0.75]
    clock[0] += 5.0  # a quiet while later: no wait
    assert pacer.delay() == 0.0


def test_a_service_that_keeps_failing_to_connect_is_skipped_for_a_while(monkeypatch):
    clock = [100.0]
    monkeypatch.setattr(pacing.time, "monotonic", lambda: clock[0])
    breaker = pacing.Breaker("Test", failures=3, cool_down_s=30)
    breaker.failed()
    breaker.failed()
    breaker.succeeded()  # answered in between: the count starts over
    breaker.failed()
    breaker.failed()
    assert not breaker.is_open()
    breaker.failed()
    assert breaker.is_open()
    clock[0] += 31
    assert not breaker.is_open()  # then tried again


def test_geoapify_stops_waiting_on_timeouts_once_it_isnt_connecting(config, monkeypatch):
    monkeypatch.setattr(geoapify, "_pacer", pacing.Pacer(1000.0))  # no waits in the test
    calls: list[str] = []

    def down(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        raise httpx.ConnectTimeout("no route")

    client = GeoapifyClient("key", httpx.AsyncClient(transport=httpx.MockTransport(down)), config,
                            asyncio.Semaphore(4))

    async def search() -> None:
        with pytest.raises(PlacesUnavailable):
            await client.search(HERE, 2.0, ["catering.restaurant"], 20)

    async def many() -> None:
        for _ in range(10):
            await search()

    asyncio.run(many())
    assert len(calls) == pacing.Breaker.FAILURES  # the rest failed at once, without a request (or a credit)
