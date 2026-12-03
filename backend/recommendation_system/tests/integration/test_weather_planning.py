"""Story 11: the plan follows the weather. A rainy forecast date trades its outdoor-heavy day for a drier date's,
outdoor places stay out of a forecast's rainy hours (must-visits excepted), places that need daylight end before
sunset, and a typical day (past the forecast) never moves or blocks anything. Without weather, nothing changes."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timedelta, timezone
from typing import Optional

from recommendation_system import engine
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, SearchPool
from recommendation_system.scheduling.pinned import FixedBlock
from recommendation_system.schemas import Activity, Day, DayWeather, GenerateRequest
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
# Barcelona, Mon Nov 2 - Fri Nov 6 (the last day is the way home). With these styles the second day is the outdoor
# one (parks, a viewpoint, nature) and the first mostly indoors.
REQUEST = make_request(endDate="2026-11-06",
                       preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
DATES = [REQUEST.start_date + timedelta(days=i) for i in range(REQUEST.day_count - 1)]
LATE = "23:59"  # a sunset that never limits anything, so a test sees only the rain


def _weather(d: date, *, chance: float = 10, rainy: tuple[int, ...] = (), sunset: str = LATE,
             source: str = "forecast") -> DayWeather:
    return DayWeather(source=source, max_precipitation_chance=chance, precipitation_likelihood=chance,
                      rainy_hours=list(rainy) if source != "typical" else [], sunset=f"{d.isoformat()}T{sunset}")


def _plan(config: RecommenderConfig, weather: Optional[dict[date, DayWeather]] = None,
          request: GenerateRequest = REQUEST, pinned: tuple[FixedBlock, ...] = ()) -> list[Day]:
    async def fetch(pool: SearchPool) -> engine.WeatherByStop:
        return {0: weather} if weather else {}

    result = asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW, pinned=pinned,
                                         weather=fetch if weather is not None else None))
    return [d for d in result.days if d.kind == "explore"]


def _visits(day: Day) -> list[Activity]:
    return [a for a in day.activities if not a.is_meal and a.source != "pinned"]


def _minutes(hhmm: str) -> int:
    hours, minutes = hhmm.split(":")
    return int(hours) * 60 + int(minutes)


def _outdoor(config: RecommenderConfig, a: Activity) -> bool:
    rules = config.weather
    if a.category in rules.daylight_categories:
        return a.primary_type not in rules.indoor_types
    return a.category in rules.outdoor_categories


def _outdoor_count(config: RecommenderConfig, day: Day) -> int:
    return sum(_outdoor(config, a) for a in _visits(day))


def _schedule(days: list[Day]) -> list[list[tuple[Optional[str], str, str]]]:
    return [[(a.place_id, a.start_time, a.end_time) for a in d.activities] for d in days]


def test_without_weather_the_plan_is_what_it_always_was(config):
    """No weather (none fetched, or an empty answer), or weather that asks nothing of the plan (dry, sunset at
    midnight): the same days, places and times."""
    plain = _plan(config)
    assert _schedule(_plan(config, {})) == _schedule(plain)
    harmless = {d: _weather(d, chance=0) for d in DATES}
    assert _schedule(_plan(config, harmless)) == _schedule(plain)
    assert all(d.weather is None for d in plain)


def test_a_rainy_forecast_date_gets_the_indoor_day(config):
    plain = _plan(config)
    rainy = DATES[1]
    outdoor_before = _outdoor_count(config, plain[1])
    assert outdoor_before >= 3  # the outdoor day, before any weather

    weather = {d: _weather(d, chance=90 if d == rainy else 10) for d in DATES}
    days = _plan(config, weather)
    assert _outdoor_count(config, days[1]) < outdoor_before
    # its outdoor day went to a drier date instead of being dropped
    assert any(_outdoor_count(config, d) >= outdoor_before - 1 for i, d in enumerate(days) if i != 1)
    # each day keeps the weather it was planned with (one day is planned again from it later)
    assert days[1].weather is not None and days[1].weather.source == "forecast"
    assert days[1].weather.max_precipitation_chance == 90


def test_a_typical_rainy_date_never_trades_its_day(config):
    plain = _plan(config)
    weather = {d: _weather(d, chance=90 if d == DATES[1] else 10, source="typical") for d in DATES}
    assert _schedule(_plan(config, weather)) == _schedule(plain)


def test_a_rainy_date_with_a_pinned_item_keeps_its_day(config):
    show = FixedBlock(pinned_id="show", title="Concert", day=DATES[1], start=_minutes("21:00"), end=_minutes("22:30"),
                      location=LatLng(41.3851, 2.1734), venue_name="Palau de la Música")
    plain = _plan(config, pinned=(show,))
    weather = {d: _weather(d, chance=90 if d == DATES[1] else 10) for d in DATES}
    days = _plan(config, weather, pinned=(show,))
    assert [a.place_id for a in _visits(days[1])] == [a.place_id for a in _visits(plain[1])]
    assert any(a.pinned_id == "show" for a in days[1].activities)  # the pinned item stays, at its time
    assert next(a for a in days[1].activities if a.pinned_id == "show").start_time == "21:00"


def test_no_outdoor_place_is_planned_in_rainy_hours(config):
    # Every date rains all day, so no day can trade: each keeps its places out of the rain.
    rain = tuple(range(10, 17))
    weather = {d: _weather(d, chance=90, rainy=rain) for d in DATES}
    days = _plan(config, weather)
    outdoor = [(d.date, a) for d in days for a in _visits(d) if _outdoor(config, a)]
    assert outdoor  # outdoor places still go before or after the rain
    for day, a in outdoor:
        assert not a.must_visit
        assert _minutes(a.end_time) <= 10 * 60 or _minutes(a.start_time) >= 17 * 60, (day, a.name, a.start_time)
    # what couldn't go outdoors stayed available: indoor places fill the rain
    assert all(_visits(d) for d in days)


def test_an_outdoor_must_visit_is_still_planned_in_the_rain(config):
    request = make_request(endDate="2026-11-06", mustVisit=[{"placeId": poi_id("Park Güell"), "name": "Park Güell"}],
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    weather = {d: _weather(d, chance=95, rainy=tuple(range(7, 23))) for d in DATES}  # rain from waking to sleeping
    days = _plan(config, weather, request=request)
    park = [a for d in days for a in _visits(d) if a.name == "Park Güell"]
    assert len(park) == 1 and park[0].must_visit
    others = [a for d in days for a in _visits(d) if _outdoor(config, a) and not a.must_visit]
    assert others == []  # nothing else outdoors in a day of rain


def test_places_that_need_daylight_end_before_a_winter_sunset(config):
    plain = _plan(config)
    assert any(_minutes(a.end_time) > 16 * 60 for d in plain for a in _visits(d)
               if a.category in config.weather.daylight_categories)  # without it, a park runs past dark

    weather = {d: _weather(d, sunset="16:30", source="typical") for d in DATES}  # daylight applies to typical days
    days = _plan(config, weather)
    margin = config.weather.daylight_margin_min
    daylight = [a for d in days for a in _visits(d)
                if a.category in config.weather.daylight_categories and a.primary_type not in config.weather.indoor_types]
    assert any(a.category == "viewpoint" for a in daylight)
    assert daylight and all(_minutes(a.end_time) <= _minutes("16:30") - margin for a in daylight)
    # indoor places still fill the evening
    assert any(_minutes(a.end_time) > 16 * 60 for d in days for a in _visits(d))


def test_a_must_visit_that_needs_daylight_is_still_planned_after_dark(config):
    """A must-visit is exempt from daylight as from rain: an observation deck (or a park) the traveler asked for is
    planned even when the day has no daylight left for it, rather than dropped."""
    request = make_request(endDate="2026-11-06", mustVisit=[{"placeId": poi_id("Park Güell"), "name": "Park Güell"}],
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    weather = {d: _weather(d, sunset="07:30", source="typical") for d in DATES}  # daylight over before breakfast ends
    days = _plan(config, weather, request=request)
    park = [a for d in days for a in _visits(d) if a.name == "Park Güell"]
    assert len(park) == 1 and park[0].must_visit and _minutes(park[0].end_time) > _minutes("07:00")
    others = [a for d in days for a in _visits(d)
              if a.category in config.weather.daylight_categories and not a.must_visit
              and a.primary_type not in config.weather.indoor_types]
    assert others == []  # every other place that needs daylight had none left


# ---- why: each day's reasons, given where the planner decides -----------------------------------------------------

def _codes(day: Day) -> list[str]:
    return [r.code.value for r in day.reasons]


def test_no_weather_no_reasons(config):
    assert all(d.reasons == [] for d in _plan(config))
    assert all(d.reasons == [] for d in _plan(config, {d: _weather(d, chance=0) for d in DATES}))


def test_a_traded_rainy_day_says_so_on_both_dates(config):
    weather = {d: _weather(d, chance=90 if d == DATES[1] else 10) for d in DATES}
    days = _plan(config, weather)
    moved = [(d.date, r.params) for d in days for r in d.reasons if r.code.value == "rain_moved"]
    assert len(moved) == 2 and moved[0][1] == moved[1][1]
    params = moved[0][1]
    assert params["from"] == DATES[1].isoformat() and params["chance"] == 90
    assert {when for when, _ in moved} == {DATES[1], date.fromisoformat(str(params["to"]))}


def test_rainy_hours_must_visits_in_the_rain_and_sunset_are_explained(config):
    request = make_request(endDate="2026-11-06", mustVisit=[{"placeId": poi_id("Park Güell"), "name": "Park Güell"}],
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    weather = {d: _weather(d, chance=90, rainy=tuple(range(10, 17)), sunset="16:30") for d in DATES}
    days = _plan(config, weather, request=request)
    rain = [r for d in days for r in d.reasons if r.code.value == "rain_indoor_hours"]
    assert rain and all(r.params == {"from": "10:00", "to": "17:00"} for r in rain)
    park_day = next(d for d in days if any(a.name == "Park Güell" for a in d.activities))
    park = next(a for a in park_day.activities if a.name == "Park Güell")
    in_rain = [r.params for r in park_day.reasons if r.code.value == "must_visit_in_rain"]
    assert in_rain == ([{"place": "Park Güell"}] if _minutes(park.start_time) < 17 * 60 and _minutes(park.end_time) > 10 * 60
                       else [])
    assert all(d.reasons.count(r) == 1 for d in days for r in d.reasons)  # each said once a day

    dark = _plan(config, {d: _weather(d, sunset="16:30") for d in DATES})
    sunset = [r.params for d in dark for r in d.reasons if r.code.value == "sunset"]
    assert sunset and all(p == {"time": "16:30"} for p in sunset)
    assert not any(r.code.value.startswith("rain") for d in dark for r in d.reasons)  # dry: nothing about rain


def test_a_must_visit_planned_in_the_rain_is_named(config):
    request = make_request(endDate="2026-11-06", mustVisit=[{"placeId": poi_id("Park Güell"), "name": "Park Güell"}],
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    weather = {d: _weather(d, chance=95, rainy=tuple(range(7, 23))) for d in DATES}
    days = _plan(config, weather, request=request)
    named = [(d.date, r.params) for d in days for r in d.reasons if r.code.value == "must_visit_in_rain"]
    park_day = next(d.date for d in days if any(a.name == "Park Güell" for a in d.activities))
    assert named == [(park_day, {"place": "Park Güell"})]


def test_typical_days_say_they_are_typical(config):
    weather = {d: _weather(d, source="typical" if d != DATES[0] else "forecast") for d in DATES}
    days = _plan(config, weather)
    assert "typical_weather" not in _codes(days[0])
    assert all("typical_weather" in _codes(d) for d in days[1:])


def test_a_rainy_day_never_trades_with_the_shorter_day_the_traveler_lands(config):
    """Landing at 1 PM makes the first day short and gives it the lighter section (stay._best_zones_to_longest_days).
    Rain on every full day leaves the landing day the only drier one, and it still doesn't trade: a full day's places
    don't fit in its afternoon."""
    landing = make_request(endDate="2026-11-06", flightTimes={"arriveAt": "2026-11-02T13:00:00"},
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    weather = {d: _weather(d, chance=10 if d == DATES[0] else 90) for d in DATES}
    plain, days = _plan(config, request=landing), _plan(config, weather, request=landing)
    assert days[0].date == DATES[0]
    assert "rain_moved" not in _codes(days[0])
    assert [a.place_id for a in _visits(days[0])] == [a.place_id for a in _visits(plain[0])]
    assert min(_minutes(a.start_time) for a in days[0].activities) >= _minutes("14:30")  # 1 PM + the airport
