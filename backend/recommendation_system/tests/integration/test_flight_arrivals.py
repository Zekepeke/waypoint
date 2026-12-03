"""Planning around the trip's flights (scheduling/flights.py): nothing is planned before the traveler has landed."""

import asyncio
from datetime import date, datetime, timezone

from recommendation_system import engine
from recommendation_system.scheduling.flights import arrivals
from recommendation_system.tests.helpers import make_request, stop

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, client, config):
    return asyncio.run(engine.generate(request, client, config, now=NOW))


def minutes(hhmm: str) -> int:
    h, m = hhmm.split(":")
    return int(h) * 60 + int(m)


def flying(arrive_at: str, **overrides):
    """Barcelona, Nov 2-5 (three days there and the day home), landing at `arrive_at`."""
    return make_request(endDate="2026-11-05", flightTimes={"arriveAt": arrive_at}, **overrides)


def test_the_day_they_land_starts_after_landing_with_only_the_meals_still_ahead(config, fake_client):
    result = run(flying("2026-11-02T13:00:00"), fake_client, config)
    first = result.days[0]
    assert first.kind == "explore" and first.date == date(2026, 11, 2)
    # Landed at 1 PM, then 90 minutes to get through the airport and to the hotel: nothing before 2:30 PM.
    assert first.activities and min(minutes(a.start_time) for a in first.activities) >= minutes("14:30")
    meals = [a for a in first.activities if a.is_meal]
    assert len(meals) == 1  # dinner: breakfast and lunch were over before the day began
    # A short day holds fewer visits than a full one: about its share of a full day's hours.
    visits = lambda day: [a for a in day.activities if not a.is_meal]  # noqa: E731
    full = config.pace["moderate"].activities_per_day
    assert len(visits(result.days[1])) == full
    assert 1 <= len(visits(first)) <= round(full * (23 * 60 - minutes("14:30")) / (16 * 60))


def test_a_day_still_in_the_air_is_spent_getting_there(config, fake_client):
    # An overnight flight: it leaves on the first day and lands the next morning.
    result = run(flying("2026-11-03T08:55:00", departure={"name": "Indianapolis, IN", "placeId": "ind"}), fake_client, config)
    assert [d.kind for d in result.days] == ["transit", "explore", "explore", "departure"]
    assert result.days[0].activities == [] and result.days[0].drive_minutes == 0
    assert result.days[0].stop_name == "Indianapolis → Barcelona"
    landed = result.days[1]
    assert min(minutes(a.start_time) for a in landed.activities) >= minutes("10:25")


def test_landing_too_late_to_do_anything_gives_the_day_to_getting_there(config, fake_client):
    result = run(flying("2026-11-02T22:10:00"), fake_client, config)
    assert [d.kind for d in result.days] == ["transit", "explore", "explore", "departure"]
    assert result.days[0].activities == []


def test_the_trips_headline_sights_still_make_it_in_around_a_short_first_day(config, fake_client):
    result = run(flying("2026-11-02T15:00:00"), fake_client, config)
    scheduled = {a.name for d in result.days for a in d.activities}
    assert {"Sagrada Família", "Park Güell"} <= scheduled


def test_a_trip_without_flight_times_plans_every_day_in_full(config, fake_client):
    result = run(make_request(endDate="2026-11-05"), fake_client, config)
    assert [d.kind for d in result.days] == ["explore", "explore", "explore", "departure"]
    assert result.days[0].activities[0].start_time < "09:00"  # breakfast, first thing


def test_a_side_trips_flight_starts_its_first_day_after_landing(config):
    dates = [date(2026, 11, d) for d in range(2, 9)]
    request = make_request(endDate="2026-11-08", flightTimes={
        "arriveAt": "2026-11-02T09:00:00", "legs": [{"index": 0, "arriveAt": "2026-11-05T12:40:00"}]})
    landed = arrivals(request, dates, config)
    assert landed.in_transit == frozenset()
    assert landed.starts == {date(2026, 11, 2): minutes("10:30"), date(2026, 11, 5): minutes("14:10")}


def test_flights_dont_change_a_road_trip_or_the_day_home(config):
    dates = [date(2026, 11, d) for d in range(2, 6)]
    # Landing on the day home (a flight that makes no sense for these dates) plans nothing differently that day.
    late = make_request(endDate="2026-11-05", flightTimes={"arriveAt": "2026-11-05T10:00:00"})
    assert date(2026, 11, 5) not in arrivals(late, dates, config).starts
    road = make_request(tripType="road_trip", endDate="2026-11-05", stops=[stop("Dallas"), stop("Austin")],
                        flightTimes={"arriveAt": "2026-11-03T10:00:00"})
    assert arrivals(road, dates, config).in_transit == frozenset()


def test_the_trips_flight_times_are_read_from_the_flight_it_shows():
    from scheduling.trip_input_adapter import flight_times_from

    seg = lambda arr: {"arrivingAt": arr}  # noqa: E731
    route = {"hasFlight": True, "flight": {"segments": [seg("2026-11-02T08:55:00"), seg("2026-11-02T20:30:00+01:00")]}}
    side = {"mode": "flight", "legs": [{"index": 0, "flight": {"segments": [seg("2026-11-05T12:40:00")]}},
                                       {"index": 1, "flight": None}]}
    times = flight_times_from(route, side, "2026-11-02", "2026-11-08")
    assert times is not None
    assert times.arrive_at == datetime(2026, 11, 2, 20, 30)  # the last segment's, at its own clock time
    assert [(leg.index, leg.arrive_at) for leg in times.legs] == [(0, datetime(2026, 11, 5, 12, 40))]
    # No flight, a flight found without times, or one landing outside the trip: nothing to plan around.
    assert flight_times_from({"hasFlight": False}, None, "2026-11-02", "2026-11-08") is None
    assert flight_times_from({"hasFlight": True, "flight": {"segments": []}}, None, "2026-11-02", "2026-11-08") is None
    assert flight_times_from(route, None, "2026-12-01", "2026-12-05") is None
    # Side trips driven (no flight found for one of them) aren't flown.
    assert flight_times_from(None, {**side, "mode": "road"}, "2026-11-02", "2026-11-08") is None
