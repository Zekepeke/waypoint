import asyncio

from recommendation_system.domain import LatLng
from recommendation_system.search.suggested_places import suggest_places
from recommendation_system.tests.fakes.places import FakePlacesClient

DALLAS, LOS_ANGELES = LatLng(32.7767, -96.797), LatLng(34.0522, -118.2437)
ALBUQUERQUE, SANTA_FE = LatLng(35.0844, -106.6504), LatLng(35.687, -105.9378)


def run(config, trip_type, stops, route=None):
    client = FakePlacesClient(config)
    return asyncio.run(suggest_places(trip_type, stops, client, config, route=route)), client


def test_a_destination_trip_is_offered_places_within_reach_of_its_main_destination(config):
    found, _ = run(config, "destination", [ALBUQUERQUE])
    assert [s.place.name for s in found] == ["Santa Fe"]
    assert found[0].kind == "city" and 0 < found[0].distance_km < 250


def test_places_the_trip_already_has_are_not_offered_again(config):
    found, _ = run(config, "destination", [ALBUQUERQUE, SANTA_FE])  # Santa Fe is already an extra destination
    assert found == []


def test_a_road_trip_is_offered_places_just_off_its_road_in_driving_order(config):
    found, _ = run(config, "road_trip", [DALLAS, LOS_ANGELES])
    names = [s.place.name for s in found]
    assert "Phoenix" in names and "Joshua Tree National Park" in names
    assert all(s.distance_km <= 50 for s in found)  # off the road
    assert [s.along_km for s in found] == sorted(s.along_km for s in found)
    park = next(s for s in found if s.kind == "park")
    assert park.reason == "National park"


def test_outside_the_stored_list_nothing_is_searched_and_none_is_returned(config):
    found, client = run(config, "destination", [LatLng(41.39, 2.17)])  # Barcelona
    assert found is None and not any(kind == "search_destinations" for kind, _ in client.calls)
