"""Acceptance: the fixes from this week's itinerary reviews, so the plans the criteria rely on hold up.

- No near-empty driving days: a drive a little over the daily maximum is one day; a longer one is split so the
  last day isn't a stub.
- Places with no known opening hours are planned in the hours their kind keeps (no museum at 8 AM or 9 PM).
- A TomTom hours search that outlives its planner's connection still goes out (no "client has been closed").
- Hotels are looked for as soon as a plan is saved, not when the page asks."""

from __future__ import annotations

import asyncio
from typing import Any
from unittest.mock import MagicMock

import httpx
import pytest

from recommendation_system import engine
from recommendation_system.domain import driving_days
from recommendation_system.places import tomtom
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.tests.acceptance.conftest import NOW
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request, stop


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


# ---- driving days ----


def test_a_drive_a_little_over_the_daily_maximum_is_one_day():
    assert driving_days(6.4 * 60, 6 * 60, 60) == 1  # El Paso to Phoenix: not 5h40 then 45 minutes
    assert driving_days(13 * 60, 6 * 60, 60) == 2  # two 6.5 h days, not 6, 6 and a 1 h stub


def test_no_driving_day_of_a_road_trip_is_a_stub_after_a_full_one(config):
    result = run(road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14"), config)
    max_min = config.road_trip.max_drive_hours_per_day * 60
    days = result.days
    for today, tomorrow in zip(days, days[1:]):
        # a night out on the road, then more driving: that next day is a real drive, not 45 minutes and meals
        if today.kind == "transit" and today.stop_index is None and tomorrow.kind == "transit":
            assert tomorrow.drive_minutes >= config.road_trip.min_last_drive_share * max_min, tomorrow.date


def test_every_driving_day_stays_near_the_daily_maximum(config):
    result = run(road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14"), config)
    limit = config.road_trip.max_drive_hours_per_day * 60 + config.road_trip.drive_overrun_min
    assert all(d.drive_minutes <= limit for d in result.days if d.kind == "transit")


# ---- opening hours ----


def test_places_with_no_known_hours_are_planned_in_their_kinds_usual_hours(config):
    for request in (make_request(), road_trip_request()):
        result = run(request, config)
        own_hours = {c.place.id: c.place.opening_periods for c in result.pool.candidates}  # its own, when known
        for day in result.days:
            for a in day.activities:
                usual = config.usual_hours.get(a.category)
                if a.is_meal or not usual or own_hours.get(a.place_id):
                    continue
                [period] = parse_opening_hours(usual)[:1]
                opens = period["open"]["hour"] * 60 + period["open"]["minute"]
                closes = period["close"]["hour"] * 60 + period["close"]["minute"] or 24 * 60
                start = int(a.start_time[:2]) * 60 + int(a.start_time[3:])
                end = int(a.end_time[:2]) * 60 + int(a.end_time[3:])
                assert opens <= start and end <= closes, (a.name, a.category, a.start_time, a.end_time)


def test_a_places_own_hours_are_never_replaced_or_stored_as_the_usual_ones(config):
    result = run(make_request(), config)
    places = {c.place.id: c.place for c in result.pool.candidates}
    for rec in result.recommendations:
        place = places[rec.place_id]
        assert rec.opening_hours == place.opening_hours  # what's stored is only ever the place's own
        assert (rec.opening_periods or None) == (place.opening_periods or None)
    assert any(p.usual_periods for p in places.values())  # some had none of their own, and were planned by them


# ---- TomTom ----


def test_a_tomtom_search_sent_after_its_planners_connection_closed_still_goes_out(monkeypatch):
    monkeypatch.setattr(tomtom, "MAX_PER_SECOND", 1000)
    sent: list[httpx.Request] = []

    def answer(request: httpx.Request) -> httpx.Response:
        sent.append(request)
        return httpx.Response(200, json={"results": []})

    monkeypatch.setattr(tomtom, "shared_http", lambda: httpx.AsyncClient(transport=httpx.MockTransport(answer)))
    own = httpx.AsyncClient(transport=httpx.MockTransport(answer))

    async def after_close() -> Any:
        await own.aclose()
        return await tomtom.TomTomHours("k", http=own).nearby(tomtom.LatLng(41.4, 2.2), 1.0, [])

    assert asyncio.run(after_close()) == [] and len(sent) == 1


# ---- hotels found as soon as the plan is saved ----


def test_generating_a_road_trip_starts_looking_for_its_hotels_right_away(monkeypatch):
    from app.schemas.hotels import TripStayHotels
    from app.services.hotels import stay_search

    started: list[str] = []

    async def find(db: Any, trip: Any, *_: Any, **__: Any) -> TripStayHotels:
        started.append(trip.id)
        return TripStayHotels()

    async def saved(trip_id: str) -> bool:
        return True

    monkeypatch.setattr(stay_search, "PREFETCH_AFTER_GENERATION", True)
    monkeypatch.setattr(stay_search, "find_stay_hotels", find)
    monkeypatch.setattr(stay_search.recommender_service, "wait_for_pending_save", saved)
    trip = MagicMock(id="trip-1", trip_type="road_trip")
    trip.preferences.suggest_hotels = True
    monkeypatch.setattr(stay_search.trips_repo, "get_trip", lambda db, trip_id: trip)

    async def generate_then_settle() -> None:
        stay_search.start_after_generation(None, trip, None, None, None)
        await asyncio.sleep(0.05)

    asyncio.run(generate_then_settle())
    assert started == ["trip-1"]


@pytest.mark.parametrize("hotels_on", [False])
def test_no_hotels_are_looked_for_after_generating_when_hotels_are_off(monkeypatch, hotels_on):
    from app.services.hotels import stay_search

    monkeypatch.setattr(stay_search, "PREFETCH_AFTER_GENERATION", True)
    trip = MagicMock(id="trip-1", trip_type="road_trip")
    trip.preferences.suggest_hotels = hotels_on
    stay_search.start_after_generation(None, trip, None, None, None)
    assert "trip-1" not in stay_search._running


# ---- a day's main place, and how long visits take ----


@pytest.mark.parametrize("request_args", [
    {},
    {"preferences": {"styles": ["museums"], "pace": "packed"}},
    {"stops": [stop("Chicago")], "preferences": {"styles": ["museums", "food"]}},  # its pillar museum shuts Mondays
])
def test_every_days_main_place_is_planned_that_day(config, request_args):
    result = run(make_request(**request_args), config)
    for day in result.days:
        if day.pillar_place_id:
            assert day.pillar_place_id in {a.place_id for a in day.activities}, (day.date, day.pillar_name)


def test_no_visit_runs_longer_than_its_kind_of_place_takes(config):
    from recommendation_system.scheduling.timing import visit_minutes

    result = run(make_request(), config)
    by_id = {c.place.id: c for c in result.pool.candidates}
    for day in result.days:
        for a in day.activities:
            if a.is_meal or a.place_id not in by_id:
                continue
            c = by_id[a.place_id]
            sc = type("S", (), {"place": c.place, "category": c.category})()
            took = (int(a.end_time[:2]) * 60 + int(a.end_time[3:])) - (int(a.start_time[:2]) * 60 + int(a.start_time[3:]))
            assert took <= visit_minutes(sc, config), (a.name, took)


# ---- road-trip nights: breakfast on the way, no hotel on the way home ----


def test_breakfast_after_a_night_on_the_road_is_in_town_or_ahead_never_back_the_way_the_trip_came(config):
    from datetime import date

    from recommendation_system.scheduling.road_trip import _RouteDay
    from recommendation_system.tests.unit.test_scheduling import _road_place, ctx

    def diner(name: str, km: float, score: float) -> Any:
        sc = _road_place(config, name, km, place_type="cafe", hours="cafe", score=score)
        return sc

    night_km = 500.0  # where last night was slept
    behind = diner("Diner 20 km back", night_km - 20, score=9)  # the best, but back the way the trip came
    in_town = diner("Cafe in town", night_km + 2, score=4)
    ahead = diner("Cafe 25 km ahead", night_km + 25, score=8)

    def breakfast(pool: list) -> Any:
        clock = _RouteDay(date(2026, 11, 3), night_km, 900, 0.75, ctx(config))
        clock.eat_in_town("Breakfast", config.meals.breakfast, pool, night_km, morning=True)
        return clock.activities[0]

    assert breakfast([behind, in_town, ahead]).name == "Cafe in town"
    eaten = breakfast([behind, ahead])  # nothing in town: on the road ahead, not back
    assert eaten.name == "Cafe 25 km ahead"
    assert breakfast([behind]).place_id is None  # only one behind: a placeholder breakfast rather than driving back
    a_few_miles_back = diner("Cafe 3 km back", night_km - 3, score=5)
    assert breakfast([behind, a_few_miles_back]).name == "Cafe 3 km back"  # within a few miles of where they slept


def test_a_round_trip_books_no_hotel_for_the_night_it_gets_home(config):
    """The last day of a round trip is the drive home: no stay covers that night (a one-way trip, which ends at its
    destination, keeps its hotel there)."""
    from app.services.hotels.stays import stays_from_plan

    result = run(road_trip_request(stops=[stop("Dallas"), stop("Grand Canyon National Park")], roundTrip=True,
                                   endDate="2026-11-12"), config)
    last = result.days[-1]
    assert last.kind == "transit"  # driving home
    assert all(last.date not in s.dates for s in stays_from_plan(result.days, result.stops))
