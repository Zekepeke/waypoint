"""Putting a pinned item into a planned day (scheduling/pinned.py) on hand-built days: only what it collides with
moves, and how."""

from __future__ import annotations

from datetime import date
from typing import Any, Optional

import pytest

from app.errors import MustVisitOverlap
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.pinned import REACH_KM, FixedBlock, km_from_plan, minutes, place_pinned
from recommendation_system.schemas import Activity, Day, GenerateRequest, LatLngOut
from recommendation_system.search import search_fingerprint
from scheduling.trip_input_adapter import trip_json_to_generate_request

DAY = date(2026, 11, 2)
HERE = LatLng(41.3851, 2.1734)


def visit(name: str, start: str, end: str, *, place_id: Optional[str] = None, meal: bool = False,
          must: bool = False, at: Optional[tuple[float, float]] = None) -> Activity:
    lat, lng = at or (HERE.lat, HERE.lng)
    return Activity(place_id=place_id if place_id is not None else (None if meal else f"p_{name}"), name=name,
                    category="restaurant" if meal else "museum", start_time=start, end_time=end, is_meal=meal,
                    must_visit=must, location=LatLngOut(lat=lat, lng=lng))


def day(*activities: Activity, kind: str = "explore", pillar: Optional[str] = None) -> Day:
    return Day(date=DAY, day_index=0, kind=kind, stop_index=0, stop_name="Barcelona", activities=list(activities),
               pillar_place_id=pillar, pillar_name=pillar)


def block(start: str, end: str, *, title: str = "Concert", venue: str = "Palau de la Música",
          venue_place_id: Optional[str] = None, at: LatLng = HERE, end_min: Optional[int] = None,
          clears: Optional[str] = None) -> FixedBlock:
    return FixedBlock(pinned_id="pin1", title=title, day=DAY, start=minutes(start),
                      end=end_min if end_min is not None else minutes(end), location=at, venue_name=venue,
                      venue_place_id=venue_place_id, url="https://example.com/e/1",
                      clears=clears)  # type: ignore[arg-type]


def slots(d: Day) -> list[tuple[str, str, str, str]]:
    return [(a.name, a.start_time, a.end_time, a.source) for a in d.activities]


def reasons(p: Any) -> dict[str, str]:
    return {x.activity.name: x.reason for x in p.displaced}


def test_the_stop_goes_in_at_its_time_and_what_it_overlaps_goes_back_to_suggestions(config):
    plan = day(visit("Museum", "09:00", "11:00"), visit("Park", "11:15", "12:00"), visit("Tower", "15:00", "16:00"),
               pillar="p_Museum")
    placed = place_pinned(plan, block("10:30", "11:30"), config)
    assert slots(placed.day) == [("Concert", "10:30", "11:30", "pinned"), ("Tower", "15:00", "16:00", "planner")]
    assert reasons(placed) == {"Museum": "suggested", "Park": "suggested"}
    stop = placed.day.activities[0]
    assert stop.pinned_id == "pin1" and stop.place_id is None and stop.website == "https://example.com/e/1"
    assert placed.day.pillar_place_id is None  # the day's main place left with it
    assert placed.warnings == []


def test_an_overlapped_meal_moves_to_a_free_slot_in_its_window(config):
    plan = day(visit("Museum", "09:00", "11:00"), visit("Lunch spot", "12:00", "13:00", meal=True))
    placed = place_pinned(plan, block("11:30", "12:45"), config)
    lunch = next(a for a in placed.day.activities if a.name == "Lunch spot")
    assert minutes(lunch.start_time) >= minutes("12:45") and minutes(lunch.start_time) <= minutes("14:00")
    assert minutes(lunch.end_time) - minutes(lunch.start_time) == 60
    moved = placed.displaced[0]
    assert moved.reason == "meal_moved" and moved.moved_to == (lunch.start_time, lunch.end_time)
    assert [a.name for a in placed.day.activities] == ["Museum", "Concert", "Lunch spot"]  # nothing else moved


def test_an_overlapped_meal_with_no_room_in_its_window_is_dropped(config):
    plan = day(visit("Lunch spot", "12:00", "13:00", meal=True), visit("Park", "13:00", "15:30"))
    placed = place_pinned(plan, block("11:00", "13:00"), config)
    assert reasons(placed) == {"Lunch spot": "meal_dropped"}
    assert [a.name for a in placed.day.activities] == ["Concert", "Park"]


def test_the_same_venue_already_in_the_day_leaves_it_by_place_id_or_name_nearby(config):
    hall = visit("Palau de la Música", "09:00", "10:00", at=(41.3876, 2.1753))  # ~310 m from the venue
    near = visit("Palau de la Música", "09:00", "10:00", at=(41.3852, 2.1735))  # ~15 m: the same place
    by_id = visit("Hall", "16:00", "17:00", place_id="tm_venue_9")
    far = place_pinned(day(hall), block("20:00", "22:00"), config)
    assert [a.name for a in far.day.activities] == ["Palau de la Música", "Concert"]  # same name, elsewhere: kept
    placed = place_pinned(day(near, by_id), block("20:00", "22:00", venue_place_id="tm_venue_9"), config)
    assert [a.name for a in placed.day.activities] == ["Concert"]
    assert reasons(placed) == {"Palau de la Música": "suggested", "Hall": "suggested"}


def test_a_must_visit_it_overlaps_refuses_the_item_or_makes_way_when_replanning(config):
    plan = day(visit("Sagrada Família", "10:00", "12:00", must=True))
    with pytest.raises(MustVisitOverlap) as refused:
        place_pinned(plan, block("11:00", "13:00"), config)
    assert refused.value.message == "This overlaps your must-visit Sagrada Família. Move or remove it first."
    replanned = place_pinned(plan, block("11:00", "13:00"), config, must_visit="make_way")
    assert reasons(replanned) == {"Sagrada Família": "suggested"}
    assert "Sagrada Família, one of your must-visits, made way for Concert" in replanned.warnings[0]


def test_on_a_travel_day_it_goes_in_over_the_road_visit_with_a_warning_and_ends_by_midnight(config):
    plan = day(visit("Roadside diner", "12:00", "12:45", meal=True), visit("Scenic stop", "21:00", "21:30"),
               kind="transit")
    placed = place_pinned(plan, block("21:00", "23:59", end_min=26 * 60), config)  # runs past midnight
    assert slots(placed.day)[-1] == ("Concert", "21:00", "23:59", "pinned")
    assert reasons(placed) == {"Scenic stop": "suggested"}
    assert placed.warnings == ["Concert at 21:00 is on a travel day: leave time for the drive around it."]


def test_pinned_items_stay_out_of_the_search_fingerprint(config):
    """Adding a concert must never search again: pinned items aren't part of the request the search is keyed on."""
    assert not any("pinned" in name for name in GenerateRequest.model_fields)
    trip: dict[str, Any] = {
        "tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-04",
        "stops": [{"placeId": "fake_barcelona", "name": "Barcelona"}], "preferences": {"budget": 1000},
    }
    pinned = {**trip, "pinnedItems": [{
        "id": "pin1", "title": "Concert", "date": "2026-11-03", "startTime": "20:00", "endTime": "22:00",
        "venue": {"name": "Palau de la Música", "lat": 41.3876, "lng": 2.1753}, "kind": "event",
        "addedBy": "u1", "addedAt": "2026-11-01T00:00:00Z", "flagged": False}]}
    assert search_fingerprint(trip_json_to_generate_request(pinned), config) == \
        search_fingerprint(trip_json_to_generate_request(trip), config)


def _at(name: str, start: str, end: str, lat: float, lng: float, meal: bool = False) -> Activity:
    return visit(name, start, end, meal=meal, at=(lat, lng))


# The Denver -> Moab driving day of a real plan (the reviewer's run), and the Moab day after it.
DRIVE = Day(date=date(2026, 12, 14), day_index=0, kind="transit", stop_index=1, stop_name="Denver → Moab", activities=[
    _at("Fire", "07:30", "08:15", 39.735492, -104.987674, meal=True),
    _at("Glenwood Canyon", "11:05", "11:50", 39.575, -107.223),
    _at("Rib City Grill", "12:35", "13:35", 39.5220791, -107.7745035, meal=True),
    _at("Colorado National Monument", "15:20", "16:20", 39.0425, -108.68611111)])
MOAB = Day(date=date(2026, 12, 15), day_index=1, kind="explore", stop_index=1, stop_name="Moab", activities=[
    _at("Moab Diner", "07:30", "08:15", 38.5704958, -109.5504162, meal=True)])


def test_a_travel_day_venue_is_measured_from_where_the_drive_is_at_that_time():
    show = FixedBlock(pinned_id="p", title="Show", day=DRIVE.date, start=minutes("19:30"), end=minutes("22:00"),
                      location=LatLng(39.7453, -104.9997), venue_name="Denver Center for the Performing Arts")
    # Evening: past Colorado National Monument with Moab next, though the day began in Denver.
    assert km_from_plan(DRIVE, show, after=MOAB) > 300  # ~326 km in a straight line
    # Grand Junction, just past the Monument, at 17:00: on the route.
    on_route = FixedBlock(pinned_id="q", title="Gig", day=DRIVE.date, start=minutes("17:00"), end=minutes("18:00"),
                          location=LatLng(39.0639, -108.5506), venue_name="Mesa Theater")
    assert km_from_plan(DRIVE, on_route, after=MOAB) < REACH_KM


def test_travel_day_warnings_say_how_far_or_what_to_do_by_the_kind_of_day(config):
    far = FixedBlock(pinned_id="p", title="Show", day=DRIVE.date, start=minutes("19:30"), end=minutes("22:00"),
                     location=LatLng(39.7453, -104.9997), venue_name="Denver Center for the Performing Arts")
    replanned = place_pinned(DRIVE, far, config, away_km=km_from_plan(DRIVE, far, after=MOAB))
    assert replanned.warnings == [f"Denver Center for the Performing Arts is about "
                                  f"{round(km_from_plan(DRIVE, far, after=MOAB))} km from where you'll be that day."]
    near = place_pinned(DRIVE, far, config, away_km=10.0)
    assert near.warnings == ["Show at 19:30 is on a travel day: leave time for the drive around it."]
    leaving = place_pinned(day(kind="departure"), block("12:00", "13:45", title="Matinee"), config, away_km=2.0)
    assert leaving.warnings == ["Matinee at 12:00 is on the day you leave: leave after it."]


# ---- a booked flight clears the day before it lands or after it leaves ----


def test_an_arriving_flight_clears_everything_before_it_lands(config):
    plan = day(visit("Breakfast spot", "08:00", "09:00", meal=True), visit("Museum", "09:30", "11:30"),
               visit("Lunch spot", "12:30", "13:30", meal=True), visit("Park", "14:00", "15:00"),
               visit("Tower", "16:30", "17:30"), visit("Dinner spot", "19:00", "20:30", meal=True))
    placed = place_pinned(plan, block("14:40", "15:25", title="SSA 118", venue="LaGuardia Airport (LGA)",
                                      clears="before"), config)
    assert [a.name for a in placed.day.activities] == ["SSA 118", "Tower", "Dinner spot"]
    assert reasons(placed) == {"Museum": "suggested", "Park": "suggested", "Breakfast spot": "meal_dropped",
                               "Lunch spot": "meal_dropped"}
    stop = placed.day.activities[0]
    assert (stop.start_time, stop.end_time) == ("14:40", "15:25")  # the flight keeps its own times


def test_a_departing_flight_clears_everything_after_it_leaves(config):
    plan = day(visit("Museum", "09:00", "11:00"), visit("Lunch spot", "12:00", "13:00", meal=True),
               visit("Market", "13:15", "14:15"), visit("Park", "15:00", "16:00"),
               visit("Dinner spot", "19:00", "20:30", meal=True))
    placed = place_pinned(plan, block("16:00", "18:30", title="AF 23", venue="JFK", clears="after"), config)
    assert [a.name for a in placed.day.activities] == ["Museum", "Lunch spot", "Market", "AF 23"]
    # Park ends 16:00, inside the BEFORE_TAKEOFF_MIN at the airport (14:30 on): it goes too.
    assert reasons(placed) == {"Park": "suggested", "Dinner spot": "meal_dropped"}


def test_an_arriving_flight_leaves_time_to_get_off_the_plane(config):
    plan = day(visit("Tower", "15:40", "16:30"), visit("Park", "16:30", "17:30"))
    placed = place_pinned(plan, block("14:40", "15:25", title="SSA 118", clears="before"), config)
    assert reasons(placed) == {"Tower": "suggested"}  # starts within AFTER_LANDING_MIN of landing


def test_a_must_visit_before_an_arriving_flight_is_refused_unless_it_makes_way(config):
    plan = day(visit("Sagrada Família", "09:00", "11:00", must=True), visit("Park", "17:00", "18:00"))
    flight = block("14:40", "15:25", title="SSA 118", clears="before")
    with pytest.raises(MustVisitOverlap):
        place_pinned(plan, flight, config)
    placed = place_pinned(plan, flight, config, must_visit="make_way")
    assert [a.name for a in placed.day.activities] == ["SSA 118", "Park"]
    assert "Sagrada Família, one of your must-visits, made way for SSA 118" in placed.warnings[0]
