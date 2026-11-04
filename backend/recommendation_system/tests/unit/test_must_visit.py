"""Must-visit geofence: is a specific place on the trip, and where?"""

import asyncio

import pytest

from recommendation_system import geo
from recommendation_system.domain import LatLng, Place
from recommendation_system.schemas import StopInput
from recommendation_system.search.must_visit import (
    Placement,
    Rejection,
    allowance_km,
    build_trip_area,
    classify,
    route_km,
)
from recommendation_system.tests.fakes.places import place_id_for, poi_id


def area_for(client, config, trip_type, *names, round_trip=False, detour_km=None, use_cache=False):
    stops = [StopInput(place_id=place_id_for(n), name=n) for n in names]
    return asyncio.run(build_trip_area(trip_type, stops, round_trip, detour_km, client, config, use_cache=use_cache))


def details(client, name):
    place = asyncio.run(client.place_details(poi_id(name)))
    assert place is not None
    return place


def test_destination_accepts_places_inside_and_rejects_another_city(config, fake_client):
    area = area_for(fake_client, config, "destination", "Barcelona")

    inside = classify(details(fake_client, "Sagrada Família"), area, config)
    assert isinstance(inside, Placement)
    assert inside.segment == "stop:0" and inside.hint == "In Barcelona"

    paris = classify(details(fake_client, "Eiffel Tower"), area, config)
    assert isinstance(paris, Rejection) and not paris.is_area
    assert "km from Barcelona" in paris.reason


def test_road_trip_accepts_the_route_and_its_cities_but_not_the_other_coast(config, fake_client):
    area = area_for(fake_client, config, "road_trip", "Dallas", "Durango")

    ranch = classify(details(fake_client, "Cadillac Ranch"), area, config)
    assert isinstance(ranch, Placement) and ranch.segment == "route"
    assert ranch.off_route_km is not None and ranch.off_route_km <= area.allowance_km

    tower = classify(details(fake_client, "Reunion Tower"), area, config)
    assert isinstance(tower, Placement) and tower.segment == "start"

    pier = classify(details(fake_client, "Santa Monica Pier"), area, config)
    assert isinstance(pier, Rejection) and "from your route" in pier.reason


def test_road_trip_allowance_scales_with_the_drive(config):
    rule = config.must_visit.road_trip_off_route
    assert allowance_km(200, None, config) == rule.min_km  # a short hop stays tight
    assert allowance_km(1000, None, config) == pytest.approx(1000 * rule.ratio)
    assert allowance_km(6000, None, config) == rule.max_km  # cross-country is capped
    assert allowance_km(200, 40, config) == 40  # never tighter than the suggestion detour


def test_destination_buffer_scales_with_the_destination(config, fake_client):
    small = area_for(fake_client, config, "destination", "West Lafayette")
    big = area_for(fake_client, config, "destination", "Los Angeles")
    rule = config.must_visit.destination_buffer
    assert rule.min_km <= small.buffer_km < big.buffer_km <= rule.max_km
    assert big.buffer_km == pytest.approx(rule.of(big.stops[0].radius_km))


def test_a_place_just_past_the_destination_is_accepted_with_a_hint(config, fake_client):
    area = area_for(fake_client, config, "destination", "Barcelona")
    monastery = details(fake_client, "Monestir de Sant Cugat")
    assert not geo.within(area.stops[0].area_bounds, monastery.location)
    verdict = classify(monastery, area, config)
    assert isinstance(verdict, Placement) and verdict.hint.startswith("Just outside Barcelona")
    # Past the buffer it's off the trip again.
    far = Place(id="far", name="Far", location=geo.offset_km(area.stops[0].location, area.stops[0].radius_km + area.buffer_km + 5, 0))
    assert isinstance(classify(far, area, config), Rejection)


def test_road_trip_allowance_follows_the_route_length(config, fake_client):
    area = area_for(fake_client, config, "road_trip", "Dallas", "Durango", detour_km=10)
    assert area.allowance_km == pytest.approx(allowance_km(route_km(area.frame), 10, config))
    short = area_for(fake_client, config, "road_trip", "Chicago", "West Lafayette")
    assert short.allowance_km < area.allowance_km

    mid = area.frame.line[len(area.frame.line) // 2]
    for north_km in (5, 30, 60, 75, 85, 120, 300):
        place = Place(id=f"p{north_km}", name="Somewhere", location=geo.offset_km(mid, north_km, 0))
        off, _ = area.frame.locate(place.location)
        verdict = classify(place, area, config)
        assert isinstance(verdict, Placement) == (off <= area.allowance_km), (north_km, off)


def test_towns_are_stops_not_must_visits(config, fake_client):
    area = area_for(fake_client, config, "destination", "Barcelona")
    city = asyncio.run(fake_client.place_details(place_id_for("Barcelona")))
    verdict = classify(city, area, config)
    assert isinstance(verdict, Rejection) and verdict.is_area


def test_parks_and_natural_features_are_fine(config, fake_client):
    area = area_for(fake_client, config, "destination", "Barcelona")
    park = Place(id="x", name="A park", location=LatLng(41.3851, 2.1734), types=("park", "natural_feature"))
    assert isinstance(classify(park, area, config), Placement)


def test_search_bounds_cover_the_whole_trip(config, fake_client):
    area = area_for(fake_client, config, "road_trip", "Dallas", "Durango")
    low, high = area.search_bounds()
    ranch = details(fake_client, "Cadillac Ranch").location
    assert geo.within((low, high), ranch)
    assert geo.within((low, high), area.stops[0].location) and geo.within((low, high), area.stops[1].location)


def test_trip_area_is_cached_between_searches(config, fake_client):
    area_for(fake_client, config, "road_trip", "Dallas", "Durango", use_cache=True)
    calls = fake_client.request_count
    again = area_for(fake_client, config, "road_trip", "Dallas", "Durango", use_cache=True)
    assert fake_client.request_count == calls
    assert again.name == "Dallas → Durango"


@pytest.mark.parametrize("round_trip", [False, True])
def test_round_trip_roles(config, fake_client, round_trip):
    area = area_for(fake_client, config, "road_trip", "Dallas", "Durango", round_trip=round_trip)
    assert area.destination == (None if round_trip else 1)
    assert area.spots == ([1] if round_trip else [])


def test_a_must_visit_in_an_extra_destination_is_on_the_trip(config):
    from recommendation_system.domain import LatLng, Place, ResolvedStop
    from recommendation_system.search.must_visit import TripArea, classify, widen

    def stop(i, name, lat, lng):
        s = ResolvedStop(index=i, query=name, name=name, place_id=name, location=LatLng(lat, lng), radius_km=10)
        s.area_bounds = (LatLng(lat - 0.1, lng - 0.1), LatLng(lat + 0.1, lng + 0.1))
        return s

    area = TripArea("destination", [stop(0, "Paris", 48.85, 2.35), stop(1, "Nice", 43.70, 7.26)], [], None, buffer_km=5)
    in_nice = Place(id="p", name="Promenade", location=LatLng(43.695, 7.25))
    found = classify(in_nice, area, config)
    assert found.segment == "stop:1" and "Nice" in found.hint  # not rejected as 600 km from Paris
    far = classify(Place(id="q", name="Far away", location=LatLng(35.0, 139.0)), area, config)
    assert hasattr(far, "reason")  # a place in neither is still refused
