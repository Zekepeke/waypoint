"""The planner on stay days with pinned items (PlanContext.fixed_blocks, day_clock.py): each pinned stop is in its day
at its time, nothing overlaps it or leaves too little time to get to or from its venue, meals move around it or are
skipped, must-visits are planned around it, and its venue isn't also a visit that day. Without any, plans are
exactly as before (also checked against saved plans when this changed)."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from typing import Optional

import pytest

from recommendation_system import engine
from recommendation_system.api import service
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.pinned import (
    AFTER_LANDING_MIN,
    BEFORE_TAKEOFF_MIN,
    EARLY_MEAL_MIN,
    PRE_EVENT_ARRIVAL_MIN,
    FixedBlock,
    minutes,
)
from recommendation_system.schemas import Day
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request, road_trip_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
DAY1, DAY2 = date(2026, 11, 2), date(2026, 11, 3)
BARCELONA = LatLng(41.3874, 2.1686)


def block(day: date, start: str, end: str, pid: str = "pin1", *, title: str = "Concert", venue: str = "Palau",
          at: LatLng = BARCELONA, place_id: Optional[str] = None, clears: Optional[str] = None) -> FixedBlock:
    return FixedBlock(pinned_id=pid, title=title, day=day, start=minutes(start), end=minutes(end), location=at,
                      venue_name=venue, venue_place_id=place_id, clears=clears)  # type: ignore[arg-type]


def plan(config, request=None, *blocks: FixedBlock):
    return asyncio.run(engine.generate(request or make_request(), FakePlacesClient(config), config, now=NOW,
                                       pinned=blocks))


def the_day(result, when: date) -> Day:
    return next(d for d in result.days if d.date == when)


def assert_clear_of_pins(day: Day) -> None:
    """In time order, nothing overlapping, and a pinned stop reached and left with the travel time it takes."""
    acts = day.activities
    assert [a.start_time for a in acts] == sorted(a.start_time for a in acts), [(a.name, a.start_time) for a in acts]
    for prev, nxt in zip(acts, acts[1:]):
        assert minutes(prev.end_time) <= minutes(nxt.start_time), (prev.name, prev.end_time, nxt.name, nxt.start_time)
        if prev.source == "pinned" or nxt.source == "pinned":
            assert minutes(prev.end_time) + nxt.travel_minutes_from_previous <= minutes(nxt.start_time), \
                (prev.name, prev.end_time, nxt.travel_minutes_from_previous, nxt.name, nxt.start_time)


def pinned_stops(day: Day) -> list[tuple[str, str, str]]:
    return [(a.pinned_id or "", a.start_time, a.end_time) for a in day.activities if a.source == "pinned"]


def test_a_block_mid_day_has_visits_before_and_after_it(config):
    result = plan(config, None, block(DAY1, "14:00", "16:00"))
    day = the_day(result, DAY1)
    assert pinned_stops(day) == [("pin1", "14:00", "16:00")]
    assert_clear_of_pins(day)
    visits = [a for a in day.activities if a.source == "planner" and not a.is_meal]
    assert any(a.end_time <= "14:00" for a in visits) and any(a.start_time >= "16:00" for a in visits)
    stop = next(a for a in day.activities if a.source == "pinned")
    assert stop.place_id is None and stop.category == "event"


def test_a_block_over_lunch_moves_lunch_after_it_or_skips_it(config):
    result = plan(config, None, block(DAY1, "12:00", "14:00"))
    day = the_day(result, DAY1)
    assert_clear_of_pins(day)
    lunch_window = config.meals.lunch
    meals = [a for a in day.activities if a.is_meal]
    lunch = [a for a in meals if minutes("11:00") <= minutes(a.start_time) <= lunch_window.latest + 60]
    for a in lunch:  # if it's kept, it's after the event and close to its window
        assert minutes(a.start_time) >= minutes("14:00")
    assert len(meals) >= 2  # breakfast and dinner are untouched


def test_two_blocks_in_one_day(config):
    result = plan(config, None, block(DAY1, "10:00", "11:30", "a"), block(DAY1, "19:00", "21:00", "b", title="Opera"))
    day = the_day(result, DAY1)
    assert pinned_stops(day) == [("a", "10:00", "11:30"), ("b", "19:00", "21:00")]
    assert_clear_of_pins(day)
    assert [a.name for a in day.activities].count("Concert") == 1


def test_blocks_at_the_start_and_the_end_of_the_day(config):
    result = plan(config, None, block(DAY1, "07:00", "09:00", "early", title="Sunrise tour"),
                  block(DAY1, "21:30", "23:30", "late", title="Late show"))
    day = the_day(result, DAY1)
    assert pinned_stops(day) == [("early", "07:00", "09:00"), ("late", "21:30", "23:30")]
    assert_clear_of_pins(day)
    assert day.activities[0].source == "pinned" and day.activities[-1].source == "pinned"
    assert any(a.source == "planner" and not a.is_meal for a in day.activities)


def test_a_must_visit_is_planned_around_a_block_not_dropped(config):
    # A bookshop nothing but the must-visit list would pick: it's only planned because it's a must-visit.
    name = "Llibreria Petita"
    request = make_request(mustVisit=[{"placeId": poi_id(name), "name": name}])
    on, visit = next((d.date, a) for d in plan(config, request).days for a in d.activities if a.name == name)
    # An event right over the time the planner gave it, across town.
    result = plan(config, request, block(on, visit.start_time, visit.end_time, at=LatLng(41.40, 2.15)))
    assert pinned_stops(the_day(result, on)) == [("pin1", visit.start_time, visit.end_time)]
    placed = [a for d in result.days for a in d.activities if a.name == name]
    assert len(placed) == 1 and placed[0].must_visit
    for d in result.days:
        assert_clear_of_pins(d)
    assert not any(name in w for w in result.warnings)


def test_the_pinned_venue_isnt_also_a_visit_that_day(config):
    before = plan(config)
    visit = next(a for a in the_day(before, DAY1).activities if a.place_id and not a.is_meal)
    venue = LatLng(visit.location.lat, visit.location.lng)
    # An evening event at a place the plan visits that day, named as the plan names it (no shared place id).
    result = plan(config, None, block(DAY1, "21:00", "22:30", venue=visit.name, at=venue))
    day = the_day(result, DAY1)
    assert visit.place_id not in [a.place_id for a in day.activities]
    assert pinned_stops(day) == [("pin1", "21:00", "22:30")]
    # ... and by the provider's id when it's the same as the place's.
    by_id = plan(config, None, block(DAY1, "21:00", "22:30", venue="Some hall", place_id=visit.place_id,
                                     at=LatLng(0, 0)))
    assert visit.place_id not in [a.place_id for a in the_day(by_id, DAY1).activities]


def test_the_pinned_venue_isnt_a_visit_on_any_day_of_the_trip(config):
    before = plan(config)
    visit = next(a for a in the_day(before, DAY2).activities if a.place_id and not a.is_meal)
    venue = LatLng(visit.location.lat, visit.location.lng)
    # The concert hall the plan would see on day 2 hosts a concert on day 1: the concert is the visit.
    result = plan(config, None, block(DAY1, "21:00", "22:30", venue=visit.name, at=venue))
    assert visit.place_id not in [a.place_id for d in result.days for a in d.activities]
    by_id = plan(config, None, block(DAY1, "21:00", "22:30", venue="Some hall", place_id=visit.place_id,
                                     at=LatLng(0, 0)))
    assert visit.place_id not in [a.place_id for d in by_id.days for a in d.activities]
    assert len(the_day(result, DAY2).activities) >= len(the_day(before, DAY2).activities) - 1  # its time is used


def test_no_blocks_or_blocks_outside_the_trip_plan_exactly_as_without(config):
    plain = plan(config)
    outside = plan(config, None, block(date(2027, 1, 1), "10:00", "12:00"))
    assert [d.model_dump() for d in plain.days] == [d.model_dump() for d in outside.days]
    assert plain.warnings == outside.warnings


def test_on_a_travel_day_the_stop_is_put_in_after_planning_even_far_from_the_drive(config):
    request = road_trip_request()
    driving = next(d for d in plan(config, request).days if d.kind == "transit")
    pin = block(driving.date, "20:00", "21:00", at=LatLng(35.0, -106.6))
    result = plan(config, request, pin)
    assert not pinned_stops(the_day(result, driving.date))  # the planner leaves travel days to the placement
    service._with_pinned(result, [pin], config)
    day = the_day(result, driving.date)
    assert pinned_stops(day) == [("pin1", "20:00", "21:00")]
    # A venue far from that day's drive: replanning keeps the stop (never refuses) and says how far it is.
    far = [w for w in result.warnings if w.startswith("Palau is about ") and w.endswith(" km from where you'll be that day.")]
    assert len(far) == 1 and not any("leave time for the drive" in w for w in result.warnings)


def test_a_stay_day_isnt_placed_twice_after_planning(config):
    pin = block(DAY1, "14:00", "16:00")
    result = plan(config, None, pin)
    before = [d.model_dump() for d in result.days]
    service._with_pinned(result, [pin], config)
    assert [d.model_dump() for d in result.days] == before


def _dinners(day: Day, config) -> list:
    """Meals that start in the afternoon or evening (dinner, moved or not)."""
    return [a for a in day.activities if a.is_meal and minutes(a.start_time) >= config.meals.dinner.earliest - 120]


def test_an_evening_event_moves_dinner_up_before_it_rather_than_skipping_it(config):
    # A 19:30 opera running past the dinner window (18:30-20:30 starts): dinner can't go after it, nor in its
    # window before it, so it starts up to 90 minutes early instead.
    result = plan(config, None, block(DAY2, "19:30", "22:00", title="Opera"))
    day = the_day(result, DAY2)
    assert_clear_of_pins(day)
    dinner = _dinners(day, config)
    assert len(dinner) == 1, [(a.name, a.start_time) for a in day.activities]
    earliest = config.meals.dinner.earliest
    assert earliest - 90 <= minutes(dinner[0].start_time) < earliest
    assert dinner[0].end_time <= "19:30"


def test_a_packed_afternoon_leaves_room_for_the_early_dinner(config):
    request = make_request(preferences={"styles": ["museums", "food", "sightseeing"], "pace": "packed"})
    result = plan(config, request, block(DAY2, "19:00", "21:30", title="Game"))
    day = the_day(result, DAY2)
    assert_clear_of_pins(day)
    dinner = _dinners(day, config)
    assert len(dinner) == 1 and dinner[0].end_time <= "19:00"


@pytest.mark.parametrize("pace", ["relaxed", "moderate", "packed"])
@pytest.mark.parametrize("start", ["18:45", "19:00", "19:15", "19:30"])
def test_visits_never_take_the_time_an_early_dinner_needs(config, pace, start):
    # Whatever the visits before it (which places a day gets changes with scoring), an evening item that leaves room
    # for dinner only before it, and only early, always gets that dinner: no visit runs into the time it needs.
    # (From 18:45: the earliest early dinner, 17:00-18:15, leaves time to get to the venue.)
    request = make_request(preferences={"styles": ["museums", "food", "sightseeing"], "pace": pace})
    result = plan(config, request, block(DAY2, start, "22:00", title="Show"))
    day = the_day(result, DAY2)
    assert_clear_of_pins(day)
    dinner = _dinners(day, config)
    assert len(dinner) == 1 and dinner[0].end_time <= start, [(a.name, a.start_time, a.end_time)
                                                             for a in day.activities]


@pytest.mark.parametrize("pace", ["relaxed", "moderate", "packed"])
@pytest.mark.parametrize("start", ["18:45", "19:00", "19:30"])
def test_an_early_dinner_is_as_late_as_still_makes_the_event(config, pace, start):
    # Not at 17:00 whatever the event's time: it ends with the way to the venue and PRE_EVENT_ARRIVAL_MIN to spare
    # (to the 5 minutes times are rounded to). Only when that would mean starting before 17:00, or before the
    # traveler can get there, is it at that earliest start instead, with less to spare.
    request = make_request(preferences={"styles": ["museums", "food", "sightseeing"], "pace": pace})
    day = the_day(plan(config, request, block(DAY2, start, "22:00", title="Show")), DAY2)
    acts = day.activities
    i = next(i for i, a in enumerate(acts) if a.source == "pinned")
    before, dinner, show = acts[i - 2], acts[i - 1], acts[i]
    assert dinner.is_meal, [(a.name, a.start_time) for a in acts]
    step = config.travel.round_to_min
    spare = minutes(show.start_time) - (minutes(dinner.end_time) + show.travel_minutes_from_previous)
    lo = config.meals.dinner.earliest - EARLY_MEAL_MIN
    arrive = -(-(minutes(before.end_time) + dinner.travel_minutes_from_previous) // step) * step
    seen = (dinner.start_time, dinner.end_time, show.travel_minutes_from_previous, spare)
    if minutes(dinner.start_time) > max(lo, arrive):
        assert PRE_EVENT_ARRIVAL_MIN <= spare < PRE_EVENT_ARRIVAL_MIN + step, seen
    else:
        assert minutes(dinner.start_time) == max(lo, arrive) and 0 <= spare, seen
    if start == "19:30":  # late enough that there's always room for the full arrival buffer
        assert spare >= PRE_EVENT_ARRIVAL_MIN, seen


@pytest.mark.parametrize("pace", ["relaxed", "moderate", "packed"])
def test_nothing_is_planned_after_an_evening_event(config, pace):
    # What didn't fit before a show that ends after the last dinner start goes to another day (or the
    # suggestions), not to a park at 22:00.
    request = make_request(preferences={"styles": ["museums", "food", "sightseeing", "parks"], "pace": pace})
    day = the_day(plan(config, request, block(DAY1, "19:00", "21:30", title="Opera")), DAY1)
    assert day.activities[-1].source == "pinned", [(a.name, a.start_time) for a in day.activities]


def test_dinner_is_skipped_only_when_even_the_early_slot_doesnt_fit(config):
    # 17:30 is too soon for a 75-minute dinner starting at 17:00 at the earliest.
    result = plan(config, None, block(DAY2, "17:30", "22:00", title="Long show"))
    day = the_day(result, DAY2)
    assert_clear_of_pins(day)
    assert _dinners(day, config) == []


def test_a_meal_skipped_for_a_pinned_item_is_a_warning_and_a_moved_one_isnt(config):
    skipped = plan(config, None, block(DAY2, "17:30", "22:00", title="Long show"))
    assert _dinners(the_day(skipped, DAY2), config) == []
    assert "No time for dinner before Long show (17:30)." in skipped.warnings
    moved = plan(config, None, block(DAY2, "19:30", "22:00", title="Opera"))
    assert _dinners(the_day(moved, DAY2), config)  # eaten early instead
    assert not any(w.startswith("No time for") for w in moved.warnings)


# ---- booked flights ----


def test_nothing_is_planned_before_an_arriving_flight_lands(config):
    result = plan(config, None, block(DAY1, "13:10", "14:05", title="IB 3012", venue="El Prat (BCN)",
                                      clears="before"))
    day = the_day(result, DAY1)
    assert_clear_of_pins(day)
    assert day.activities[0].source == "pinned" and day.activities[0].start_time == "13:10"
    after = day.activities[1:]
    assert after and all(minutes(a.start_time) >= minutes("14:05") + AFTER_LANDING_MIN for a in after)
    assert any(not a.is_meal for a in after)  # the afternoon is still planned
    assert not any("breakfast" in w.lower() for w in result.warnings)  # not a meal skipped: not there yet


def test_nothing_is_planned_after_a_departing_flight_leaves(config):
    # A planned day (the fixture's last day is a departure day without stops: placed as a travel day is, by
    # place_pinned, in test_pinned_placement).
    result = plan(config, None, block(DAY2, "15:00", "17:00", title="IB 3013", venue="El Prat (BCN)",
                                      clears="after"))
    day = the_day(result, DAY2)
    assert_clear_of_pins(day)
    assert day.activities[-1].source == "pinned" and day.activities[-1].start_time == "15:00"
    assert all(minutes(a.end_time) <= minutes("15:00") - BEFORE_TAKEOFF_MIN for a in day.activities[:-1])
    assert not any("dinner" in w.lower() for w in result.warnings)
