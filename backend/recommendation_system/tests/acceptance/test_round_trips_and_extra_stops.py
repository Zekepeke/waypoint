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
    assert found and all(s.kind in ("city", "park") and s.distance_km <= 250 for s in found)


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
