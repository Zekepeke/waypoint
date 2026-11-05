"""Acceptance: round trips, additional stops (road trips) and additional destinations (destination trips).

Criteria covered:
- a trip can be a round trip and have additional stops or destinations;
- a road trip's additional stops are on its route, each with activities;
- a round trip's way home is its own route, with activities distinct from the way out, sized to the trip's days;
- additional destinations are flown to (and back to the main destination) with suggestions of their own;
- the planning page suggests cities and parks to add, and adding one puts it on the trip."""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone

import pytest

from app.errors import StopsInvalid
from app.schemas.trips import PlaceItem, TripOut
from app.services.additional_locations import cheapest_position, destination_fields
from recommendation_system import engine, geo
from recommendation_system.domain import LatLng
from recommendation_system.search.suggested_places import suggest_places
from recommendation_system.tests.acceptance.conftest import NOW, trip_doc
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request, stop

DALLAS, LOS_ANGELES, ALBUQUERQUE = LatLng(32.7767, -96.797), LatLng(34.0522, -118.2437), LatLng(35.0844, -106.6504)


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


def sights(result, day_filter=lambda d: True) -> list:
    return [a for d in result.days if day_filter(d) for a in d.activities if a.place_id and not a.is_meal]


# ---- road trips: additional stops ----


def test_each_additional_stop_is_on_the_route_with_activities_there(config):
    result = run(road_trip_request(), config)  # Dallas, the Grand Canyon, Yosemite
    assert [s.name for s in result.stops][:3] == ["Dallas", "Grand Canyon National Park", "Yosemite National Park"]
    assert [(leg.from_stop, leg.to_stop) for leg in result.legs][:2] == [(0, 1), (1, 2)]  # driven through, in order
    for index in (1, 2):
        at_stop = [a for d in result.days if d.stop_index == index for a in d.activities if not a.is_meal]
        assert at_stop, f"no activities at stop {index}"


def test_a_long_drive_with_days_to_spare_adds_a_city_worth_a_stop_on_the_way(config):
    result = run(road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14"), config)
    phoenix = next(s for s in result.stops if s.name == "Phoenix")
    assert phoenix.days >= 1 and any("on the way" in w for w in result.warnings)


# ---- round trips ----


def round_trip(config, end="2026-11-12"):
    return run(road_trip_request(stops=[stop("Dallas"), stop("Grand Canyon National Park")], roundTrip=True,
                                 endDate=end), config)


def test_a_round_trip_comes_home_by_a_route_of_its_own(config):
    result = round_trip(config)
    order = [(leg.from_stop, leg.to_stop) for leg in result.legs]
    assert order[0] == (0, 1) and order[-1][1] == 0  # out to the Grand Canyon, and back to Dallas
    assert len(order) >= 3  # not straight back: home through a place of its own (Carlsbad Caverns)
    assert result.stops[order[1][1]].name == "Carlsbad Caverns National Park"


def test_the_way_home_has_different_activities_than_the_way_out(config):
    result = round_trip(config)
    seen = [a.place_id for a in sights(result)]
    assert len(seen) == len(set(seen))  # nothing planned twice


def test_a_round_trip_with_no_destination_goes_as_far_as_its_days_allow(config):
    result = run(road_trip_request(stops=[stop("Dallas")], roundTrip=True, endDate="2026-11-09"), config)
    picked = result.stops[1]
    assert picked.name == "Austin" and any("was chosen" in w for w in result.warnings)


def test_a_round_trip_too_short_for_any_destination_asks_for_one(config):
    with pytest.raises(StopsInvalid):
        run(road_trip_request(stops=[stop("Dallas")], roundTrip=True, endDate="2026-11-02"), config)


# ---- destination trips: additional destinations ----


def test_each_additional_destination_gets_its_own_days_and_suggestions(config):
    result = run(make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08"), config)
    days = {s.name: s.days for s in result.stops}
    assert days["Barcelona"] >= 2 and days["Paris"] >= 1
    assert any(d.stop_index == 1 for d in result.days)  # days at Paris
    assert any(r.segment == "stop:1" for r in result.recommendations)  # suggestions found there
    # from the main destination to the extra and back to it, before the flight home
    assert [(leg.from_stop, leg.to_stop) for leg in result.legs] == [(0, 1), (1, 0)]


def test_flights_to_the_additional_destinations_are_priced_with_the_trip(config):
    result = run(make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08"), config)
    assert result.budget.transport.side_trips_usd > 0


# ---- suggested cities and parks to add ----


def test_a_destination_trip_is_offered_places_within_reach_to_add(config):
    found = asyncio.run(suggest_places("destination", [ALBUQUERQUE], FakePlacesClient(config), config))
    assert found and all(s.kind in ("city", "park") and s.distance_km <= 966 for s in found)  # within 600 mi


def test_a_road_trip_is_offered_places_just_off_its_road_in_driving_order(config):
    found = asyncio.run(suggest_places("road_trip", [DALLAS, LOS_ANGELES], FakePlacesClient(config), config))
    assert found and all(s.distance_km <= 50 for s in found)
    assert [s.along_km for s in found] == sorted(s.along_km for s in found)


def test_adding_a_suggested_place_makes_it_an_additional_destination():
    trip = TripOut.model_validate(trip_doc(additionalStops=[], additionalStopPlaceIds=[]))
    fields = destination_fields(trip, PlaceItem(place_id="sd", name="San Diego", description="San Diego, CA"))
    assert fields["additionalStops"] == ["San Diego, CA"] and fields["additionalStopPlaceIds"] == ["sd"]
    with pytest.raises(StopsInvalid):  # and it can't be added twice
        destination_fields(trip.model_copy(update={"additional_stop_place_ids": ["sd"]}),
                           PlaceItem(place_id="sd", name="San Diego"))


def test_a_stop_added_to_a_road_trip_goes_where_it_adds_the_least_driving():
    path = [DALLAS, LOS_ANGELES]
    assert cheapest_position(path, ALBUQUERQUE) == 1  # between the start and the end, never before the start
    assert geo.haversine_km(DALLAS, ALBUQUERQUE) < geo.haversine_km(DALLAS, LOS_ANGELES)



# ---- the last day of a destination trip: the way home only ----


def test_a_destination_trips_last_day_is_only_the_way_home(config):
    result = run(make_request(endDate="2026-11-06"), config)
    last = result.days[-1]
    assert last.kind == "departure" and last.activities == [] and last.stop_name.startswith("Barcelona →")
    assert all(d.kind == "explore" and d.activities for d in result.days[:-1])


def test_coming_back_from_the_last_extra_destination_is_the_same_day_as_the_flight_home(config):
    from datetime import date, timedelta
    from app.services.flights.side_trips import side_trip_legs
    result = run(make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08"), config)
    last = result.days[-1]
    assert last.kind == "departure" and last.stop_name.startswith("Paris → Barcelona")  # back, then home
    assert result.days[-2].stop_name == "Paris"  # the night before is spent at the extra destination
    dates = [date(2026, 11, 2) + timedelta(days=i) for i in range(7)]
    [leg] = side_trip_legs("Barcelona", ["Paris"], dates)
    assert leg.return_date == "2026-11-08"  # the flight back from Paris is dated the day home


def test_the_night_before_the_day_home_is_booked_where_the_traveler_is(config):
    from app.services.hotels.stays import stays_from_plan
    result = run(make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08"), config)
    stays = stays_from_plan(result.days, result.stops, trip_type="destination")
    assert stays[-1].name == "Paris" and stays[-1].check_out.isoformat() == "2026-11-08"
    assert all(result.days[-1].date not in s.dates for s in stays)  # no night after the day home


def test_the_suggested_places_come_with_their_photos_and_none_is_looked_up_again(trip_api, monkeypatch):
    from recommendation_system.storage import repository as repo
    stop_ = {"index": 0, "name": "Los Angeles", "location": {"lat": 34.05, "lng": -118.24}}
    places = [{"placeId": "wd_Q1", "name": "San Diego", "latitude": 32.7, "longitude": -117.2, "kind": "city",
               "reason": "Major city", "distanceKm": 180.0, "imageUrl": "https://sd.jpg", "photoChecked": True},
              {"placeId": "wd_Q2", "name": "Santa Barbara", "latitude": 34.4, "longitude": -119.7, "kind": "city",
               "reason": "Historic city", "distanceKm": 140.0}]
    reads = []
    monkeypatch.setattr(repo, "load_latest", lambda db, trip_id: {"stops": [stop_], "suggestedPlaces": places})
    monkeypatch.setattr(repo, "load_place_photos", lambda db, trip_id: reads.append(trip_id) or {
        "wd_Q2": repo.photo_fields("https://sb.jpg", "Wikimedia Commons", None)})
    found = {p["name"]: p for p in trip_api.get("/trips/trip-1/suggested-places").json()["places"]}
    assert found["San Diego"]["imageUrl"] == "https://sd.jpg"  # stored with the plan
    assert found["Santa Barbara"]["imageUrl"] == "https://sb.jpg" and found["Santa Barbara"]["photoChecked"]  # since
    assert reads == ["trip-1"]  # the photos found since: one read
    places[1].update({"imageUrl": "https://sb.jpg", "photoChecked": True})
    trip_api.get("/trips/trip-1/suggested-places")
    assert reads == ["trip-1"]  # every place has its photo: nothing more read


# ---- the trip form's choices: a round trip, stops on the way, extra destinations ----


def test_a_road_trips_round_trip_and_stops_on_the_way_are_saved_and_planned():
    from app.schemas.trips import TripCreate
    from scheduling.trip_input_adapter import trip_json_to_generate_request
    from recommendation_system.tests.fakes.places import place_id_for
    made = TripCreate.model_validate({
        "name": "Texas loop", "tripType": "road_trip", "startDate": "2026-12-04", "endDate": "2026-12-10",
        "startingCity": "Dallas, TX", "startingCityPlaceId": place_id_for("Dallas"),
        "endingCity": "Austin, TX", "endingCityPlaceId": place_id_for("Austin"), "roundTrip": True,
        "stopsAlongWay": ["Waco, TX"], "stopsAlongWayPlaceIds": ["place_waco"],
        "preferences": {"budget": 1500}})
    assert made.round_trip is True and made.stops_along_way == ["Waco, TX"]
    planned = trip_json_to_generate_request({**made.model_dump(by_alias=True), "id": "t1"})
    assert planned.round_trip is True
    assert [s.name.split(",")[0] for s in planned.stops][:3] == ["Dallas", "Waco", "Austin"]  # the stop on the way


def test_a_destination_trips_extra_destinations_are_saved_and_planned():
    from app.schemas.trips import TripCreate
    from scheduling.trip_input_adapter import trip_json_to_generate_request
    from recommendation_system.tests.fakes.places import place_id_for
    made = TripCreate.model_validate({
        "name": "Spain and France", "tripType": "destination", "startDate": "2026-12-04", "endDate": "2026-12-10",
        "primaryDestination": "Barcelona, Spain", "primaryDestinationPlaceId": place_id_for("Barcelona"),
        "additionalStops": ["Paris, France"], "additionalStopPlaceIds": [place_id_for("Paris")],
        "preferences": {"budget": 3000}})
    assert made.additional_stops == ["Paris, France"]
    planned = trip_json_to_generate_request({**made.model_dump(by_alias=True), "id": "t1"})
    assert [s.name.split(",")[0] for s in planned.stops] == ["Barcelona", "Paris"]  # the hub, then the extra
