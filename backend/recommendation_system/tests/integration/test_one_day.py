"""Story 11: one stay day planned again (scheduling/one_day.py), from the stored plan and places, without touching the
rest of the trip."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from functools import lru_cache
from typing import Any

from recommendation_system import engine
from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.one_day import (
    DayConstraints,
    constraint_problem,
    day_hash,
    regenerate_stay_day,
)
from recommendation_system.scheduling.pinned import FixedBlock, minutes
from recommendation_system.scheduling.weather_rules import is_outdoor
from recommendation_system.schemas import Activity, Day, DayReason, DayReasonCode, DayWeather
from recommendation_system.schemas.request import FlightTimes
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.domain import ScoredCandidate
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request

REQUEST = make_request(endDate="2026-11-06", mustVisit=[{"placeId": poi_id("Park Güell"), "name": "Park Güell"}],
                       preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})


@lru_cache(maxsize=1)
def _generated() -> engine.GenerationResult:
    config = get_recommender_config()
    return asyncio.run(engine.generate(REQUEST, FakePlacesClient(config), config,
                                       now=datetime(2026, 10, 1, tzinfo=timezone.utc)))


def _regen(day: Day, *, constraints: DayConstraints = DayConstraints(), exclude: tuple[str, ...] = (),
           pinned: tuple[FixedBlock, ...] = (), weather: Any = "stored") -> Day:
    result = _generated()
    others = [d.model_copy(deep=True) for d in result.days if d.date != day.date]
    return regenerate_stay_day(day, others, [r.model_copy(deep=True) for r in result.recommendations],
                               result.pool.bubbles, result.pool.stops[0], REQUEST, pinned,
                               day.weather if weather == "stored" else weather, constraints, exclude,
                               get_recommender_config())


def _day(i: int = 1) -> Day:
    return _generated().days[i].model_copy(deep=True)


def _visits(day: Day) -> list[Activity]:
    return [a for a in day.activities if not a.is_meal and a.source == "planner"]


def _outdoor(config: RecommenderConfig, a: Activity) -> bool:
    rec = next(r for r in _generated().recommendations if r.place_id == a.place_id)
    sc = ScoredCandidate(candidate=candidate_from_recommendation(rec), score=rec.score, breakdown={}, reasons=[])
    return is_outdoor(sc, config)


def test_the_same_inputs_give_the_same_day_and_hash():
    first, second = _regen(_day()), _regen(_day())
    assert first.model_dump() == second.model_dump() and day_hash(first) == day_hash(second)
    assert day_hash(_regen(_day(), constraints=DayConstraints(pace="relaxed"))) != day_hash(first)


def test_it_plans_a_different_day_from_the_days_own_places():
    before, after = _day(), _regen(_day())
    old = {a.place_id for a in _visits(before) if not a.must_visit}
    assert old and not old & {a.place_id for a in _visits(after)}  # the current planner stops aren't offered again
    others = {a.place_id for d in _generated().days if d.date != before.date for a in d.activities if a.place_id}
    assert not others & {a.place_id for a in after.activities if a.place_id}  # nor anything on another day
    assert (after.date, after.day_index, after.kind, after.stop_index) == (before.date, before.day_index, "explore", 0)


def test_no_restaurant_is_repeated_from_another_day():
    other_meals = {a.place_id for d in _generated().days if d.date != _day().date for a in d.activities
                   if a.is_meal and a.place_id}
    for constraints in (DayConstraints(), DayConstraints(pace="relaxed", indoor_only=True)):
        meals = {a.place_id for a in _regen(_day(), constraints=constraints).activities if a.is_meal and a.place_id}
        assert not meals & other_meals


def test_indoor_only_plans_nothing_outdoors(config):
    assert any(_outdoor(config, a) for a in _visits(_day()))  # the day was an outdoor one
    after = _regen(_day(), constraints=DayConstraints(indoor_only=True))
    assert _visits(after) and not any(_outdoor(config, a) for a in _visits(after) if not a.must_visit)


def test_a_relaxed_pace_is_for_this_day_only(config):
    after = _regen(_day(), constraints=DayConstraints(pace="relaxed"))
    assert len([a for a in _visits(after) if not a.must_visit]) <= config.pace["relaxed"].activities_per_day


def test_avoided_places_and_kinds_stay_out():
    plain = _regen(_day())
    avoid_id = _visits(plain)[0].place_id
    kind = next(a.category for a in _visits(plain) if not a.must_visit)
    after = _regen(_day(), constraints=DayConstraints.model_validate({"avoid": {"placeIds": [avoid_id], "categories": [kind]}}))
    assert avoid_id not in {a.place_id for a in after.activities}
    assert kind not in {a.category for a in _visits(after) if not a.must_visit}


def test_places_earlier_previews_offered_are_left_out():
    first = _regen(_day())
    offered = tuple(a.place_id for a in _visits(first) if a.place_id and not a.must_visit)
    second = _regen(_day(), exclude=offered)
    assert day_hash(second) != day_hash(first)
    assert not set(offered) & {a.place_id for a in second.activities}


def test_pinned_items_and_the_travelers_own_stops_keep_their_times():
    day = _day()
    hand_added = day.activities[3].model_copy(update={"source": "user"})
    day.activities[3] = hand_added
    show = FixedBlock(pinned_id="show", title="Flamenco", day=day.date, start=minutes("21:00"), end=minutes("22:30"),
                      location=LatLng(41.3851, 2.1734), venue_name="Tablao")
    after = _regen(day, pinned=(show,))
    kept = [a for a in after.activities if a.source == "user"]
    assert [a.model_dump() for a in kept] == [hand_added.model_dump()]  # back exactly as it was, at its time
    pinned = [a for a in after.activities if a.pinned_id == "show"]
    assert [(a.start_time, a.end_time) for a in pinned] == [("21:00", "22:30")]
    starts = [a.start_time for a in after.activities]
    assert starts == sorted(starts)


def test_stops_stored_without_a_source_count_as_the_planners():
    raw = _day().model_dump(by_alias=True, mode="json")
    for activity in raw["activities"]:
        activity.pop("source", None)
    old = Day.model_validate(raw)
    assert all(a.source == "planner" for a in old.activities)
    assert not {a.place_id for a in _visits(old) if not a.must_visit} & {a.place_id for a in _visits(_regen(old))}


def test_the_days_must_visit_stays():
    day = next(d for d in _generated().days if any(a.must_visit for a in d.activities)).model_copy(deep=True)
    assert any(a.must_visit and a.name == "Park Güell" for a in _regen(day).activities)
    indoor = _regen(day, constraints=DayConstraints(indoor_only=True))
    assert any(a.must_visit and a.name == "Park Güell" for a in indoor.activities)  # an outdoor must-visit too


def test_the_days_stored_weather_plans_it_and_its_reasons_are_new(config):
    day = _day()
    day.weather = DayWeather(source="typical", sunset=f"{day.date.isoformat()}T16:30")
    day.reasons = [DayReason(code=DayReasonCode.RAIN_MOVED, params={"from": "2026-11-03", "to": "2026-11-04"})]
    after = _regen(day)
    daylight = [a for a in _visits(after) if a.category in config.weather.daylight_categories and not a.must_visit
                and a.primary_type not in config.weather.indoor_types]
    assert all(minutes(a.end_time) <= minutes("16:00") for a in daylight)
    codes = [r.code for r in after.reasons]
    assert DayReasonCode.RAIN_MOVED not in codes  # the old day's reasons are gone
    assert codes[-1] == DayReasonCode.REGENERATED and after.reasons[-1].params == {"pace": "default", "indoor_only": False}
    assert DayReasonCode.TYPICAL_WEATHER in codes
    assert after.weather == day.weather


def test_unknown_kinds_and_places_are_named(config):
    recs = _generated().recommendations
    assert constraint_problem(DayConstraints(), recs, config) is None
    bad_kind = DayConstraints.model_validate({"avoid": {"categories": ["volcano"]}})
    assert "volcano" in (constraint_problem(bad_kind, recs, config) or "")
    bad_place = DayConstraints.model_validate({"avoid": {"placeIds": ["nowhere_1"]}})
    assert "nowhere_1" in (constraint_problem(bad_place, recs, config) or "")


def test_a_full_generation_after_a_regenerated_day_keeps_its_pinned_items_and_must_visits():
    """Regenerating one day, then the whole trip: the pinned item keeps its day and time, and the must-visit is still
    planned. (A full generation plans every day from scratch, so the traveler's own hand-added stops are not carried
    over: "Generating again replaces these edits", PUT /plan/days.)"""
    config = get_recommender_config()
    day = _day()
    show = FixedBlock(pinned_id="show", title="Flamenco", day=day.date, start=minutes("21:00"), end=minutes("22:30"),
                      location=LatLng(41.3851, 2.1734), venue_name="Tablao")
    regenerated = _regen(day, pinned=(show,), constraints=DayConstraints(pace="relaxed", indoor_only=True))
    assert any(a.pinned_id == "show" for a in regenerated.activities)

    again = asyncio.run(engine.generate(REQUEST, FakePlacesClient(config), config, pinned=(show,),
                                        now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    pinned = [(d.date, a.start_time, a.end_time) for d in again.days for a in d.activities if a.pinned_id == "show"]
    assert pinned == [(day.date, "21:00", "22:30")]
    assert any(a.must_visit and a.name == "Park Güell" for d in again.days for a in d.activities)


def test_a_day_with_nothing_else_left_gets_its_own_stops_back():
    """Widening, last step: when nothing outside the day can fill it (here every other place is excluded), the day's
    current stops are allowed back rather than leaving it empty. Another day's places never are."""
    day = next(d for d in _generated().days if d.kind == "explore" and not any(a.must_visit for a in d.activities))
    own = {a.place_id for a in _visits(day)}
    elsewhere = {a.place_id for d in _generated().days if d.date != day.date for a in d.activities if a.place_id}
    everything_else = tuple(r.place_id for r in _generated().recommendations
                            if r.place_id not in own and r.place_id not in elsewhere)
    after = _regen(day.model_copy(deep=True), exclude=everything_else)
    back = {a.place_id for a in _visits(after)}
    assert back and back <= own
    assert not back & elsewhere


def test_widening_stops_at_the_first_step_that_fills_the_day(config):
    """With places to spare, the day is planned from its own section, as before: no stop is taken from farther off."""
    day = _day()
    section = set(day.section.bubbles) if day.section else set()
    after = _regen(day.model_copy(deep=True))
    recs = {r.place_id: r for r in _generated().recommendations}
    new = [recs[a.place_id] for a in _visits(after) if not a.must_visit]
    assert len(new) >= config.pace[REQUEST.preferences.pace].activities_per_day
    assert all(r.bubble_index in section for r in new)


def test_a_regenerated_landing_day_starts_after_the_flight_lands(config):
    """The day the traveler lands at 1 PM is planned again from the same time the whole trip's plan gave it (1 PM plus
    the way from the airport), with only the visits a short day holds."""
    landing = REQUEST.model_copy(update={"flight_times": FlightTimes.model_validate({"arriveAt": "2026-11-02T13:00:00"})})
    result = asyncio.run(engine.generate(landing, FakePlacesClient(config), config,
                                         now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    day = result.days[0].model_copy(deep=True)
    assert day.kind == "explore" and day.date.isoformat() == "2026-11-02"
    others = [d.model_copy(deep=True) for d in result.days if d.date != day.date]
    after = regenerate_stay_day(day, others, [r.model_copy(deep=True) for r in result.recommendations],
                                result.pool.bubbles, result.pool.stops[0], landing, (), None, DayConstraints(), (),
                                config)
    assert after.activities
    start = config.day.arrival_buffer_min + minutes("13:00")
    assert min(minutes(a.start_time) for a in after.activities) >= start
    assert len([a for a in after.activities if a.is_meal]) == 1  # dinner: breakfast and lunch were over
    short_day = round(config.pace["moderate"].activities_per_day * (config.day.sleep - start)
                      / (config.day.sleep - config.day.wake))
    assert len([a for a in _visits(after) if not a.must_visit]) <= short_day
