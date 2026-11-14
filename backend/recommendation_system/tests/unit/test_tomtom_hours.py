"""TomTom opening hours in planning: filled into food/drink/shop searches where OSM has none, written in OSM's format
so the scheduler, plan edits, the trip page and the assistant all read the same hours. Never fails a search."""

import asyncio
from datetime import datetime, timezone
from typing import Any

import httpx
import pytest

from recommendation_system.domain import LatLng, Place
from recommendation_system.domain.candidate import Candidate, ScoredCandidate
from recommendation_system.places import OpenDataPlacesClient, opendata
from recommendation_system.places import tomtom
from recommendation_system.places.opening_hours import format_opening_hours, parse_opening_hours
from recommendation_system.places.tomtom import LivePlace, fill_hours
from recommendation_system.schemas.conversion import candidate_from_recommendation, to_recommendation

BARCELONA = LatLng(41.385, 2.181)


@pytest.fixture(autouse=True)
def _fresh_caches() -> None:
    opendata._search_cache.clear()
    tomtom.reset_tomtom_state()


@pytest.mark.parametrize("hours", [
    "Mo-Fr 09:00-18:00; Sa 10:00-14:00",
    "Mo 07:00-01:00; Tu-Sa 07:00-02:00; Su 08:00-01:00",
    "Tu-Su 09:30-18:00",
    "Mo-Su 10:00-14:00,16:00-20:00",
    "Mo-Su 18:00-24:00",
    "24/7",
])
def test_formatted_hours_read_back_the_same(hours: str) -> None:
    periods = parse_opening_hours(hours)
    text = format_opening_hours(periods)
    assert text is not None and parse_opening_hours(text) == periods


def test_formatted_hours_name_closed_days() -> None:
    assert format_opening_hours(parse_opening_hours("Tu-Su 09:30-18:00")) == "Mo off; Tu-Su 09:30-18:00"
    assert format_opening_hours(None) is None


WEEK = [{"open": {"day": d, "hour": 8, "minute": 0}, "close": {"day": d, "hour": 22, "minute": 0}} for d in range(7)]


def _live(name: str, at: LatLng, periods: Any = WEEK) -> LivePlace:
    return LivePlace(id=f"tomtom:{name}", name=name, category="restaurant", location=at, address=None, periods=periods)


def test_fill_hours_only_where_osm_has_none_and_only_for_the_same_place() -> None:
    no_hours = Place(id="a", name="Bar Celta", location=BARCELONA)
    osm_hours = Place(id="b", name="Can Paixano", location=BARCELONA, opening_hours="Mo-Sa 09:00-22:30",
                      opening_periods=parse_opening_hours("Mo-Sa 09:00-22:30"))
    elsewhere = Place(id="c", name="Bar Celta", location=LatLng(41.40, 2.20))  # same name, 3 km away
    filled = fill_hours([no_hours, osm_hours, elsewhere], [_live("Bar Celta Pulperia", BARCELONA),
                                                          _live("Can Paixano", BARCELONA)])
    assert filled == 1
    assert no_hours.opening_hours == "Mo-Su 08:00-22:00" and no_hours.hours_source == "tomtom"
    assert no_hours.is_open_for(1, 9 * 60, 10 * 60)
    assert osm_hours.opening_hours == "Mo-Sa 09:00-22:30" and osm_hours.hours_source is None
    assert elsewhere.opening_hours is None


def test_names_in_any_script_match() -> None:
    kyoto = LatLng(35.0036, 135.7681)
    udon = Place(id="u", name="京うどん 三よしや", location=kyoto)
    pushkin = Place(id="p", name="Ресторан Пушкин", location=kyoto)
    filled = fill_hours([udon, pushkin], [_live("京うどん　三よしや", kyoto), _live("ресторан пушкин", kyoto)])
    assert filled == 2 and udon.hours_source == "tomtom" and pushkin.hours_source == "tomtom"
    other = Place(id="o", name="別の店", location=kyoto)
    assert fill_hours([other], [_live("京うどん 三よしや", kyoto)]) == 0


def test_hours_source_survives_storage_and_replanning() -> None:
    place = Place(id="a", name="Bar Celta", location=BARCELONA, opening_hours="Mo-Su 08:00-22:00",
                  opening_periods=WEEK, hours_source="tomtom")
    candidate = Candidate(place=place, category="restaurant", segment="stop")
    scored = ScoredCandidate(candidate=candidate, score=1.0, breakdown={}, reasons=[], status="suggested", rank=1)
    rec = to_recommendation(scored, datetime(2026, 10, 24, tzinfo=timezone.utc))
    assert rec.hours_source == "tomtom"
    assert candidate_from_recommendation(rec).place.hours_source == "tomtom"


def _feature(name: str, categories: list[str], osm_id: int, **raw: Any) -> dict[str, Any]:
    return {"type": "Feature", "properties": {
        "name": name, "lat": BARCELONA.lat, "lon": BARCELONA.lng, "categories": categories, "country_code": "es",
        "city": "Barcelona", "formatted": f"{name}, Barcelona, Spain", "place_id": f"51{osm_id}",
        "datasource": {"sourcename": "openstreetmap", "raw": {"osm_type": "n", "osm_id": osm_id, **raw}},
    }}


def _tomtom_result(name: str) -> dict[str, Any]:
    days = [f"2026-10-{d}" for d in range(24, 31)]
    return {"id": name, "position": {"lat": BARCELONA.lat, "lon": BARCELONA.lng},
            "poi": {"name": name, "categorySet": [{"id": 7315}], "categories": ["restaurant"],
                    "openingHours": {"mode": "nextSevenDays", "timeRanges": [
                        {"startTime": {"date": d, "hour": 12, "minute": 0}, "endTime": {"date": d, "hour": 23, "minute": 0}}
                        for d in days]}}}


def _client(config: Any, handler: Any, tomtom_key: str = "tt-key") -> OpenDataPlacesClient:
    return OpenDataPlacesClient(geoapify_key="geo-key", mapbox_token="", config=config, tomtom_key=tomtom_key,
                                http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _no_fame(config: Any) -> Any:
    config = config.model_copy(deep=True)
    config.sources.osm_fame_lookups = False
    return config


def test_meal_search_fills_hours_from_tomtom_in_the_same_search(config: Any) -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "api.tomtom.com":
            assert request.url.params["openingHours"] == "nextSevenDays"
            return httpx.Response(200, json={"results": [_tomtom_result("Bar Celta")]})
        return httpx.Response(200, json={"features": [
            _feature("Bar Celta", ["catering.restaurant"], 1),
            _feature("Can Paixano", ["catering.restaurant"], 2, opening_hours="Mo-Sa 09:00-22:30"),
        ]})

    client = _client(_no_fame(config), handler)
    places = {p.name: p for p in asyncio.run(client.search_nearby(BARCELONA, 1.0, ["restaurant"]))}
    assert sorted(hosts) == ["api.geoapify.com", "api.tomtom.com"]
    assert places["Bar Celta"].opening_hours == "Mo-Su 12:00-23:00"
    assert places["Bar Celta"].hours_source == "tomtom"
    assert places["Can Paixano"].opening_hours == "Mo-Sa 09:00-22:30" and places["Can Paixano"].hours_source is None
    assert client.request_count == 2

    # The merged result is cached with the search: asking again sends nothing.
    again = {p.name: p for p in asyncio.run(_client(_no_fame(config), handler).search_nearby(BARCELONA, 1.0, ["restaurant"]))}
    assert again["Bar Celta"].hours_source == "tomtom" and len(hosts) == 2


def test_sight_searches_never_ask_tomtom(config: Any) -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json={"features": [_feature("Museu Picasso", ["entertainment.museum"], 3)]})

    asyncio.run(_client(_no_fame(config), handler).search_nearby(BARCELONA, 1.0, ["museum"]))
    assert hosts == ["api.geoapify.com"]


def test_no_key_means_no_tomtom(config: Any) -> None:
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json={"features": [_feature("Bar Celta", ["catering.restaurant"], 1)]})

    [place] = asyncio.run(_client(_no_fame(config), handler, tomtom_key="").search_nearby(BARCELONA, 1.0, ["restaurant"]))
    assert hosts == ["api.geoapify.com"] and place.opening_hours is None


@pytest.mark.parametrize("failure", ["error", "slow"])
def test_tomtom_failing_or_slow_never_fails_the_search(config: Any, monkeypatch: pytest.MonkeyPatch, failure: str) -> None:
    monkeypatch.setattr(opendata, "TOMTOM_GRACE_S", 0.05)

    async def slow_nearby(self: object, *args: object, **kwargs: object) -> None:
        await asyncio.sleep(1)

    if failure == "slow":
        monkeypatch.setattr(tomtom.TomTomHours, "nearby", slow_nearby)

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.tomtom.com":
            return httpx.Response(500, text="down")
        return httpx.Response(200, json={"features": [_feature("Bar Celta", ["catering.restaurant"], 1)]})

    [place] = asyncio.run(_client(_no_fame(config), handler).search_nearby(BARCELONA, 1.0, ["restaurant"]))
    assert place.name == "Bar Celta" and place.opening_hours is None


def test_planning_respects_tomtom_hours(config: Any) -> None:
    """A place TomTom says opens at noon isn't open for breakfast: the scheduler's own check now sees it."""
    place = Place(id="a", name="Bar Celta", location=BARCELONA)
    fill_hours([place], [_live("Bar Celta", BARCELONA, [
        {"open": {"day": d, "hour": 12, "minute": 0}, "close": {"day": d, "hour": 23, "minute": 0}} for d in range(7)
    ])])
    assert not place.is_open_for(1, 8 * 60, 9 * 60)
    assert place.is_open_for(1, 19 * 60, 20 * 60)


def _ok(results: list[dict[str, Any]]) -> httpx.Response:
    return httpx.Response(200, json={"results": results})


def test_searches_around_one_spot_share_a_request(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tomtom, "MAX_PER_SECOND", 1000)
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _ok([_tomtom_result("Bar Celta")])

    client = tomtom.TomTomHours("k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))

    async def both() -> tuple[Any, Any]:
        return await asyncio.gather(client.nearby(BARCELONA, 1.0, ["restaurant"]), client.nearby(BARCELONA, 1.0, ["cafe"]))

    restaurants, cafes = asyncio.run(both())
    assert len(sent) == 1
    assert [p.name for p in restaurants] == ["Bar Celta"] and cafes == []  # filtered per caller


def test_rate_limited_request_is_retried_once(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(tomtom, "RETRY_AFTER_S", 0.0)
    monkeypatch.setattr(tomtom, "MAX_PER_SECOND", 1000)
    statuses = iter([429, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        status = next(statuses)
        return _ok([_tomtom_result("Bar Celta")]) if status == 200 else httpx.Response(429)

    client = tomtom.TomTomHours("k", http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    places = asyncio.run(client.nearby(BARCELONA, 1.0, []))
    assert places is not None and [p.name for p in places] == ["Bar Celta"]
    assert client.request_count == 2


def test_requests_are_spaced_under_tomtoms_rate_limit(monkeypatch: pytest.MonkeyPatch) -> None:
    """Requests that start together are given slots 1/MAX_PER_SECOND apart (checked on the waits it schedules, not
    on wall-clock timing, which a busy machine skews)."""
    from recommendation_system.places import pacing

    monkeypatch.setattr(tomtom._pacer, "per_second", 20)  # 50 ms apart
    clock = [100.0]
    monkeypatch.setattr(pacing.time, "monotonic", lambda: clock[0])
    waits: list[float] = []

    async def no_sleep(seconds: float) -> None:
        waits.append(round(seconds, 3))

    monkeypatch.setattr(pacing.asyncio, "sleep", no_sleep)
    client = tomtom.TomTomHours("k", http=httpx.AsyncClient(transport=httpx.MockTransport(lambda request: _ok([]))))

    async def three() -> None:
        await asyncio.gather(*(client.nearby(LatLng(41.38 + i / 100, 2.17), 1.0, []) for i in range(3)))

    asyncio.run(three())
    assert client.request_count == 3
    assert sorted(waits) == [0.05, 0.1]  # the first goes at once, then 50 ms and 100 ms later


def test_a_search_still_running_after_its_planner_closed_its_client_is_sent_on_a_live_one(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(tomtom, "MAX_PER_SECOND", 1000)
    sent: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return _ok([_tomtom_result("Bar Celta")])

    shared = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    monkeypatch.setattr(tomtom, "shared_http", lambda: shared)
    own = httpx.AsyncClient(transport=httpx.MockTransport(handler))

    async def closed_first() -> Any:
        await own.aclose()  # the planner that owned it is done
        return await tomtom.TomTomHours("k", http=own).nearby(BARCELONA, 1.0, [])

    places = asyncio.run(closed_first())
    assert places is not None and [p.name for p in places] == ["Bar Celta"] and len(sent) == 1
