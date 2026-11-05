"""The tools for everything else about a trip: settings and people, route, travel time, schedule check, flight,
whole-trip weather."""

import asyncio
import json
from datetime import date
from typing import Any

from app.schemas.flights import AirportLocation, FlightRouteResult, FlightSegment
from recommendation_system.schemas import Day
from recommendation_system.schemas.common import LatLngOut
from recommendation_system.schemas.itinerary import LegOut, StopOut
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.types import ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.read.trip_info import clear_flight_cache
from trip_assistant.tools.registry import ToolContext, ToolRegistry

REGISTRY = ToolRegistry(READ_TOOLS)


def _ctx(trip: Any = None, days: Any = None, latest: Any = None, **extra: Any) -> ToolContext:
    snap = build_snapshot(trip or fx.trip(), fx.days() if days is None else days, latest or fx.latest())
    return ToolContext(trip_id="trip-1", trip=snap.trip, user_id="owner-1", snapshot=snap, today=date(2026, 10, 30),
                       preloaded_places=fx.recommendations(), **extra)


def _call(name: str, args: dict[str, object], ctx: ToolContext | None = None) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx or _ctx()))
    assert result.ok, result.content
    return json.loads(result.content)


def test_trip_details_say_which_must_visits_made_it_and_who_is_on_the_trip() -> None:
    details = _call("get_trip_details", {})
    assert details["must_visit"] == [
        {"name": "Louvre Museum", "on_itinerary": [{"day": 1, "start": "09:00", "end": "11:30"}]},
        {"name": "Sacré-Cœur", "status": "not in the plan",
         "planner_note": "Couldn't fit Sacré-Cœur into your plan: it isn't open while you're nearby."},
    ]
    assert details["members"] == [{"name": "owner_1", "role": "owner"}, {"name": "editor_1", "role": "editor"}]
    assert "email" not in json.dumps(details) and "latitude" not in json.dumps(details)
    assert details["packing_list"] == ["Umbrella", "Comfortable shoes"]
    assert details["places_to_avoid"] == ["Tourist Trap Diner"]
    assert details["sharing"] == "private to members"
    assert details["preferences"]["pace"] == "moderate"
    assert "max_drive_hours_per_day" not in details["preferences"]  # road-trip settings only on road trips


def _road_trip_ctx() -> ToolContext:
    stops = [StopOut(index=0, query="Denver", name="Denver", location=LatLngOut(lat=39.74, lng=-104.99), radius_km=10,
                     days=1),
             StopOut(index=1, query="Moab", name="Moab", location=LatLngOut(lat=38.57, lng=-109.55), radius_km=10,
                     days=1)]
    latest = {**fx.latest(), "stops": [s.model_dump(by_alias=True, mode="json") for s in stops],
              "legs": [LegOut(index=0, from_stop=0, to_stop=1, distance_km=571.4, duration_min=332,
                              transit_days=1).model_dump(by_alias=True)]}
    days = [
        Day(date=date(2026, 12, 2), day_index=0, kind="transit", stop_index=0, stop_name="Denver → Moab",
            drive_minutes=332, overnight="Grand Junction"),
        Day(date=date(2026, 12, 3), day_index=1, kind="explore", stop_index=1, stop_name="Moab"),
    ]
    trip = fx.trip().model_copy(update={"trip_type": "road_trip", "starting_city": "Denver", "ending_city": "Moab"})
    return _ctx(trip=trip, days=days, latest=latest)


def test_route_lists_the_drives_and_overnight_towns() -> None:
    route = _call("get_route", {}, _road_trip_ctx())
    assert route["legs"] == [{"from": "Denver", "to": "Moab", "distance_km": 571, "driving_time": "5 h 32 min",
                              "driving_days": 1}]
    assert route["driving_days"] == [{"day": 1, "date": "2026-12-02", "stretch": "Denver → Moab",
                                      "driving_time": "5 h 32 min", "overnight": "Grand Junction"}]
    assert route["overnight_towns"] == [{"day": 1, "town": "Grand Junction"}]
    road_prefs = _call("get_trip_details", {}, _road_trip_ctx())["preferences"]
    assert (road_prefs["stop_frequency"], road_prefs["route_style"]) == ("some", "fastest")
    assert "note" in _call("get_route", {})  # a destination trip: no drives between stops


def test_travel_time_between_two_places_by_name_or_id() -> None:
    walk = _call("get_travel_time", {"from_place": "Louvre", "to_place": "p_bistro"})
    assert (walk["from"], walk["to"], walk["mode"]) == ("Louvre Museum", "Bistro Lunch", "walk")
    assert 0.1 < walk["straight_line_km"] < 0.3 and walk["estimated_minutes"] > 0
    far = _call("get_travel_time", {"from_place": "Louvre Museum", "to_place": "Eiffel Tower"})
    assert far["straight_line_km"] > 3 and far["mode"] == "drive" and "not live directions" in far["note"]
    assert _call("get_travel_time", {"from_place": "Louvre", "to_place": "Atlantis"})["found"] is False


def test_schedule_check_finds_closed_stops_tight_connections_and_rain() -> None:
    days = fx.days()
    days[0].activities[2].travel_minutes_from_previous = 120  # 90 min between lunch and Orsay
    days[1].activities[0].category = "park"
    days[1].activities[0].weather = None
    days[1].weather = days[0].weather  # 60% rain
    check = _call("check_schedule", {}, _ctx(days=days))
    issues = {(i["name"], i["issue"]) for i in check["issues"]}
    assert ("Musée d'Orsay", "closed then") in issues  # Tu-Su hours, planned on a Monday
    assert ("Musée d'Orsay", "tight connection") in issues
    assert ("Eiffel Tower", "outdoors with rain likely") in issues
    assert check["all_clear"] is False and "Swap/Remove" in check["how_to_fix"]
    assert _call("check_schedule", {"day": 3})["all_clear"] is True


def _flight() -> FlightRouteResult:
    cdg = AirportLocation(iata="CDG", name="Charles de Gaulle", latitude=49.0, longitude=2.55)
    ord_ = AirportLocation(iata="ORD", name="O'Hare", latitude=41.97, longitude=-87.9)
    return FlightRouteResult(origin_airport=ord_, destination_airport=cdg, airline="Air France", flight_number="AF137",
                             price_formatted="$812", duration_text="8h 35m", stops=0,
                             segments=[FlightSegment(origin=ord_, destination=cdg, airline="Air France",
                                                     flight_number="AF137", departing_at="2026-11-01T17:40",
                                                     arriving_at="2026-11-02T08:15", duration="8h 35m")])


def test_flight_matches_the_trip_page_and_says_when_it_is_a_sample() -> None:
    clear_flight_cache()
    asked: list[dict[str, object]] = []

    async def lookup(**kwargs: object) -> FlightRouteResult:
        asked.append(kwargs)
        return _flight()

    trip = fx.trip().model_copy(update={"starting_city": "Chicago"})
    flight = _call("get_flight", {}, _ctx(trip=trip, flights=lookup, flights_test_mode=True))
    assert (flight["airline"], flight["flight_number"], flight["from"], flight["price"]) == (
        "Air France", "AF137", "O'Hare (ORD)", "$812")
    assert "sample flights" in flight["source"]
    assert asked == [{"departure_city": "Chicago", "destination_city": "Paris, France",
                      "departure_date": date(2026, 11, 2), "return_date": date(2026, 11, 4), "preferred_airline": None}]
    _call("get_flight", {}, _ctx(trip=trip, flights=lookup))
    assert len(asked) == 1  # cached
    assert "no departure city" in _call("get_flight", {}, _ctx(flights=lookup))["note"]
    assert _call("get_flight", {}, _ctx(trip=trip))["note"] == "Flight search isn't set up on this server."


def test_weather_for_the_whole_trip() -> None:
    """Asking for weather without a day returns every day of the trip, noting days with no forecast."""
    weather = _call("get_weather", {})
    assert [d["day"] for d in weather["days"]] == [1, 2, 3]
    assert weather["days"][0]["condition"] == "Light rain"
    assert "note" in weather["days"][1]  # nothing stored and no weather service
