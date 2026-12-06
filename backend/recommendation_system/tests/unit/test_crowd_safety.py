"""A room of people planning at once can't run out the day's Geoapify credits: credits are counted (and kept in
Firestore), a city's searches are kept in Firestore so planning it again costs nothing, and past the day's budget new
cities are refused up front with the ones that can still be planned."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.errors import AtCapacity
from recommendation_system.api import capacity
from recommendation_system.domain import LatLng, Place, ResolvedStop
from recommendation_system.places import OpenDataPlacesClient, geoapify, opendata, pacing
from recommendation_system.places.geoapify import GeoapifyClient
from recommendation_system.places.geoapify_usage import GeoapifyUsage, credits_for, usage
from recommendation_system.places.stored_searches import (
    COLLECTION,
    StoredSearches,
    place_from_dict,
    place_to_dict,
    stop_from_dict,
    stop_to_dict,
)
from recommendation_system.schemas import GenerateRequest

HERE = LatLng(41.385, 2.181)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(geoapify, "_pacer", pacing.Pacer(1000.0))  # no waits
    opendata._autocomplete_cache.clear()
    opendata._search_cache.clear()
    opendata._area_cache.clear()
    usage.reset()


def _features(n: int) -> dict[str, Any]:
    return {"features": [{"type": "Feature", "properties": {
        "name": f"Bar {i}", "lat": 41.385 + i / 10_000, "lon": 2.181, "categories": ["catering.restaurant"],
        "datasource": {"sourcename": "openstreetmap", "raw": {"osm_type": "n", "osm_id": 1000 + i}},
    }} for i in range(n)]}


# --- counting credits ---

@pytest.mark.parametrize(("path", "results", "credits"), [
    ("/v2/places", 0, 1), ("/v2/places", 20, 1), ("/v2/places", 21, 2), ("/v2/places", 160, 8),
    ("/v1/geocode/search", 10, 1), ("/v2/place-details", 1, 1), ("/v1/routing", 0, 1),
])
def test_what_a_geoapify_answer_costs(path: str, results: int, credits: int) -> None:
    assert credits_for(path, _features(results)) == credits


def test_every_geoapify_answer_is_counted(config) -> None:
    client = GeoapifyClient("key", httpx.AsyncClient(transport=httpx.MockTransport(
        lambda request: httpx.Response(200, json=_features(45)))), config, asyncio.Semaphore(4))
    asyncio.run(client.search(HERE, 2.0, ["catering.restaurant"], 60))
    assert usage.spent_today() == 3


class _Store:
    def __init__(self) -> None:
        self.days: dict[str, int] = {}
        self.fail = False

    def read(self, day: str) -> int:
        return self.days.get(day, 0)

    def add(self, day: str, n: int) -> None:
        if self.fail:
            raise RuntimeError("firestore down")
        self.days[day] = self.days.get(day, 0) + n


def test_the_days_credits_are_kept_in_the_store_and_read_back() -> None:
    store = _Store()
    store.days["2026-12-04"] = 2000  # spent before this process started (a redeploy)
    counted = GeoapifyUsage(day=lambda: "2026-12-04")
    counted.attach(store.read, store.add)
    assert asyncio.run(counted.credits_today()) == 2000
    counted.record(7)
    assert counted.spent_today() == 2007  # counted before it's written
    counted.flush()
    assert store.days["2026-12-04"] == 2007 and counted.spent_today() == 2007

    store.fail = True
    counted.record(5)
    counted.flush()  # a failed write is kept for the next one, and still counted
    assert counted.spent_today() == 2012
    store.fail = False
    counted.flush()
    assert store.days["2026-12-04"] == 2012


def test_the_budget() -> None:
    counted = GeoapifyUsage(day=lambda: "2026-12-04")
    counted.record(2499)
    assert not asyncio.run(counted.over_budget(2500))
    counted.record(1)
    assert asyncio.run(counted.over_budget(2500))
    assert not asyncio.run(counted.over_budget(0))  # 0: the check is off


def test_a_new_day_starts_from_zero() -> None:
    today = ["2026-12-04"]
    counted = GeoapifyUsage(day=lambda: today[0])
    counted.record(3000)
    today[0] = "2026-12-05"
    assert counted.spent_today() == 0


# --- places and stops as stored ---

def test_places_and_stops_come_back_as_they_were_stored() -> None:
    place = Place(id="osm_n1", name="Bar 1", location=LatLng(41.3, 2.1), types=("restaurant", "tapas_restaurant"),
                  primary_type="tapas_restaurant", includes=("The Pietà",), notability=12,
                  opening_periods=[{"open": {"day": 1, "hour": 9, "minute": 0},
                                    "close": {"day": 1, "hour": 17, "minute": 0}}])
    assert place_from_dict(place_to_dict(place)) == place
    stop = ResolvedStop(index=0, query="Barcelona", name="Barcelona", place_id="51abc", location=LatLng(41.38, 2.17),
                        radius_km=7.5, viewport=(LatLng(41.3, 2.0), LatLng(41.5, 2.3)), types=["area"],
                        country_code="es")
    assert stop_from_dict(stop_to_dict(stop)) == stop


# --- searches kept in Firestore (emulator) ---

@pytest.fixture
def stored(emulator_db) -> StoredSearches:
    for doc in emulator_db.collection(COLLECTION).list_documents():
        doc.delete()
    return StoredSearches(lambda: emulator_db)


def _counting(calls: list[str], results: int = 30) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json=_features(results))

    return httpx.MockTransport(handler)


def _open_client(config, calls: list[str], stored: StoredSearches, budget: int = 0) -> OpenDataPlacesClient:
    return OpenDataPlacesClient(geoapify_key="k", mapbox_token="", config=config, stored=stored, daily_budget=budget,
                                http=httpx.AsyncClient(transport=_counting(calls)))


async def _settle() -> None:
    while opendata._storing:
        await asyncio.gather(*list(opendata._storing))


def test_a_city_searched_once_costs_nothing_the_next_time(config, stored: StoredSearches) -> None:
    calls: list[str] = []

    async def plan_twice() -> tuple[list[Place], list[Place]]:
        first = await _open_client(config, calls, stored).search_nearby(HERE, 2.0, ["restaurant"])
        await _settle()
        opendata._search_cache.clear()  # a redeploy: the process's memory is gone, Firestore isn't
        again = await _open_client(config, calls, stored).search_nearby(HERE, 2.0, ["restaurant"])
        return first, again

    first, again = asyncio.run(plan_twice())
    assert calls == ["/v2/places"]  # one search, one credit or two, once
    assert [p.id for p in again] == [p.id for p in first] and len(again) == 30


def test_past_the_budget_a_known_spot_answers_with_what_it_has(config, stored: StoredSearches) -> None:
    calls: list[str] = []

    async def run() -> list[Place]:
        await _open_client(config, calls, stored, budget=2500).search_nearby(HERE, 2.0, ["restaurant", "cafe"])
        await _settle()
        opendata._search_cache.clear()
        usage.record(2500)
        return await _open_client(config, calls, stored, budget=2500).search_nearby(HERE, 2.0, ["restaurant"])

    found = asyncio.run(run())
    assert calls == ["/v2/places"]  # the second search (other types, same spot) spent nothing
    assert found and all("restaurant" in p.types for p in found)


def test_past_the_budget_autocomplete_asks_photon_alone(config, monkeypatch: pytest.MonkeyPatch,
                                                         stored: StoredSearches) -> None:
    client = _open_client(config, [], stored, budget=100)
    asked: list[str] = []

    async def photon(text: str) -> list[object]:
        asked.append("photon")
        return []

    async def geoapify_autocomplete(text: str) -> list[object]:
        asked.append("geoapify")
        return []

    monkeypatch.setattr(client.photon, "autocomplete", photon)
    monkeypatch.setattr(client.geoapify, "autocomplete_once", geoapify_autocomplete)
    usage.record(100)
    asyncio.run(client.autocomplete("Chic"))
    assert asked == ["photon"]


def test_an_expired_search_is_searched_again(config, emulator_db) -> None:
    later = [datetime.now(timezone.utc)]
    stored = StoredSearches(lambda: emulator_db, ttl_s=60, now=lambda: later[0])
    stored.put(("k", 1), "nearby", [{"x": 1}])
    assert stored.get(("k", 1)) == [{"x": 1}]
    later[0] += timedelta(seconds=61)
    assert stored.get(("k", 1)) is None


# --- the gate ---

def _request(*stops: tuple[str, str], trip_type: str = "destination") -> GenerateRequest:
    return GenerateRequest.model_validate({
        "tripType": trip_type, "startDate": "2027-05-14", "endDate": "2027-05-16",
        "stops": [{"placeId": pid, "name": name} for pid, name in stops],
    })


@pytest.fixture
def cities(emulator_db):
    for doc in emulator_db.collection(capacity.CITIES).list_documents():
        doc.delete()
    now = datetime.now(timezone.utc)
    for i, (pid, name) in enumerate([("p-chicago", "Chicago"), ("p-rome", "Rome"), ("p-old", "Old Town")]):
        emulator_db.collection(capacity.CITIES).document(pid).set(
            {"placeId": pid, "name": name, "cachedAt": now - timedelta(days=30 if pid == "p-old" else i)})
    return emulator_db


def test_under_the_budget_anything_goes(cities) -> None:
    asyncio.run(capacity.check(cities, _request(("p-new", "Lima")), 2500))


def test_past_the_budget_a_new_city_is_refused_with_the_cached_ones(cities) -> None:
    usage.record(2500)
    with pytest.raises(AtCapacity) as refused:
        asyncio.run(capacity.check(cities, _request(("p-new", "Lima")), 2500))
    # most recent first; a city cached longer ago than its searches are kept isn't offered
    assert refused.value.message == "We're at capacity for new cities today. Try one of these: Chicago, Rome."


def test_past_the_budget_cached_cities_can_still_be_planned(cities) -> None:
    usage.record(2500)
    asyncio.run(capacity.check(cities, _request(("p-chicago", "Chicago"), ("p-rome", "Rome")), 2500))
    with pytest.raises(AtCapacity):  # a road trip searches the way between them too
        asyncio.run(capacity.check(cities, _request(("p-chicago", "Chicago"), ("p-rome", "Rome"),
                                                    trip_type="road_trip"), 2500))
    with pytest.raises(AtCapacity):  # one new stop is a new city
        asyncio.run(capacity.check(cities, _request(("p-chicago", "Chicago"), ("p-new", "Lima")), 2500))


def test_no_cached_cities_yet() -> None:
    assert capacity.capacity_message([]) == "We're at capacity for new cities today. Please try again tomorrow."


def test_a_freshly_searched_destination_becomes_a_cached_city(cities) -> None:
    stop = ResolvedStop(index=0, query="Lima", name="Lima", place_id="p-lima", location=LatLng(-12.0, -77.0),
                        radius_km=10.0, country_code="pe")

    async def run() -> None:
        capacity.remember(cities, _request(("p-lima", "Lima")), [stop])
        await asyncio.gather(*list(capacity._writing))

    asyncio.run(run())
    assert "p-lima" in {c["placeId"] for c in capacity.cached_cities(cities)}


# --- the example trip ---

def test_the_example_trip_is_planned_once_and_only_ever_viewed(emulator_db, fake_client,
                                                                monkeypatch: pytest.MonkeyPatch) -> None:
    from app import dependencies as app_dependencies
    from app.dependencies import GUEST_PROFILE
    from app.errors import NotAMember
    from app.premade import demo
    from app.services import access
    from recommendation_system.api import dependencies as rs_dependencies
    from recommendation_system.storage import repository as plan_repo

    monkeypatch.setattr(app_dependencies, "get_weather_service", lambda settings, db: None)  # no live weather
    monkeypatch.setattr(rs_dependencies, "get_photo_finder", lambda: None)  # nor photo lookups
    emulator_db.recursive_delete(emulator_db.collection("trips").document(demo.DEMO_TRIP_ID))
    example = demo.DemoTrip(name="Four days in Chicago", city="Chicago", country="USA", summary="Chicago, Illinois",
                            start=date(2027, 5, 14), days=4, styles=("sightseeing", "museums", "food"))

    said = asyncio.run(demo.seed(emulator_db, fake_client, demo=example))
    assert said.startswith("example-trip: 'Four days in Chicago' planned from Chicago, IL, USA")
    days = plan_repo.load_days(emulator_db, demo.DEMO_TRIP_ID)
    assert [d.kind for d in days] == ["explore", "explore", "explore", "departure"]
    assert all(d.activities for d in days[:3])

    searched = fake_client.request_count
    assert "already has a plan" in asyncio.run(demo.seed(emulator_db, fake_client, demo=example))
    assert fake_client.request_count == searched  # a re-run spends nothing

    trip = access.load_trip_for_role(emulator_db, GUEST_PROFILE, demo.DEMO_TRIP_ID, "viewer")  # signed out: views
    assert trip.is_public and trip.visibility == "public" and not trip.is_shared_on_homepage
    with pytest.raises(NotAMember):  # and can't edit, nor can anyone but its owner, the system account
        access.load_trip_for_role(emulator_db, GUEST_PROFILE.model_copy(update={"uid": "someone"}),
                                  demo.DEMO_TRIP_ID, "editor")


def test_the_example_trip_needs_its_city_in_the_search() -> None:
    from app.premade import demo
    from recommendation_system.domain import LocationOption

    options = [LocationOption(place_id="x", name="Chicago Heights", description="Chicago Heights, IL, United States",
                              types=["city"])]
    with pytest.raises(demo.DemoSeedError, match="no Chicago in United States"):
        demo.pick_city(options, demo.DEMO)


@pytest.mark.parametrize("country", ["United States of America", "United States", "USA", "U.S.A.", "US"])
def test_the_example_trip_finds_its_city_whatever_the_geocoder_calls_the_country(country: str) -> None:
    from app.premade import demo
    from recommendation_system.domain import LocationOption

    # what Geoapify answered for "Chicago" on the real project: the suburb, then the city
    options = [
        LocationOption(place_id="heights", name="Chicago Heights", description=f"Chicago Heights, IL, {country}",
                       types=["city"]),
        LocationOption(place_id="chicago", name="Chicago", description=f"Chicago, IL, {country}", types=["city"]),
        LocationOption(place_id="ontario", name="Chicago", description="Chicago, Ontario, Canada", types=["city"]),
    ]
    assert demo.pick_city(options, demo.DEMO).place_id == "chicago"


def test_the_example_trip_wont_take_its_city_from_another_country() -> None:
    from app.premade import demo
    from recommendation_system.domain import LocationOption

    options = [LocationOption(place_id="x", name="Chicago", description="Chicago, Ontario, Canada", types=["city"])]
    with pytest.raises(demo.DemoSeedError, match="no Chicago in United States"):
        demo.pick_city(options, demo.DEMO)
