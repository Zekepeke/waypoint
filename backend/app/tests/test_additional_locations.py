"""Adding a suggested city or park to a trip (app/services/additional_locations.py)."""
import asyncio
from datetime import date, datetime, timezone
from typing import Any

import pytest

from app.errors import StopsInvalid
from app.schemas.trips import PlaceItem, TripMember, TripOut, TripPreferencesOut
from app.services.additional_locations import (
    cheapest_position,
    destination_fields,
    destination_places_fields,
    find_stop,
    road_trip_fields,
    road_trip_places_fields,
)
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.tests.fakes.places import FakePlacesClient, place_id_for

DALLAS, DURANGO, LOS_ANGELES = LatLng(32.7767, -96.797), LatLng(37.2753, -107.8801), LatLng(34.0522, -118.2437)
ALBUQUERQUE, PHOENIX = LatLng(35.0844, -106.6504), LatLng(33.4484, -112.074)


def _trip(trip_type: str = "destination", **extra: Any) -> TripOut:
    return TripOut(
        id="trip-1", name="Trip", trip_type=trip_type, start_date=date(2026, 6, 1), end_date=date(2026, 6, 10),
        is_round_trip=False, visibility="private", destination_summary="Somewhere",
        preferences=TripPreferencesOut(budget=1500),
        trip_members={"owner-1": TripMember(role="owner", joined_at=datetime.now(timezone.utc))},
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc), **extra,
    )


def item(name: str, place_id: str) -> PlaceItem:
    return PlaceItem(place_id=place_id, name=name, description=f"{name}, USA")


def test_the_suggestion_is_found_as_the_location_search_knows_it_near_where_it_is():
    config = get_recommender_config()
    stop = asyncio.run(find_stop(FakePlacesClient(config), "Durango", DURANGO))
    assert stop.place_id == place_id_for("Durango")
    with pytest.raises(StopsInvalid):  # a place of that name, but not this one
        asyncio.run(find_stop(FakePlacesClient(config), "Durango", LOS_ANGELES))


def test_a_destination_trip_gets_it_as_an_additional_destination_once():
    trip = _trip(primary_destination="Albuquerque, NM", additional_stops=["Phoenix, AZ"],
                 additional_stop_place_ids=["phx"], stops=[item("Albuquerque", "abq")])
    fields = destination_fields(trip, item("Santa Fe", "sf"))
    assert fields == {"additionalStops": ["Phoenix, AZ", "Santa Fe, USA"], "additionalStopPlaceIds": ["phx", "sf"]}
    full = _trip(stops=[item("Albuquerque", "abq"), item("Phoenix", "phx")])
    assert [s["placeId"] for s in destination_fields(full, item("Santa Fe", "sf"))["stops"]] == ["abq", "phx", "sf"]
    with pytest.raises(StopsInvalid):
        destination_fields(trip, item("Phoenix", "phx"))


def test_a_road_trip_gets_it_where_it_adds_the_least_driving():
    trip = _trip("road_trip", stops=[item("Dallas", "dal"), item("Phoenix", "phx"), item("Los Angeles", "la")])
    located = {"dal": DALLAS, "phx": PHOENIX, "la": LOS_ANGELES}
    fields = road_trip_fields(trip, item("Albuquerque", "abq"), ALBUQUERQUE, located, 10)
    assert [s["placeId"] for s in fields["stops"]] == ["dal", "abq", "phx", "la"]  # on the way to Phoenix
    assert fields["stopsAlongWayPlaceIds"] == ["abq", "phx"]


def test_a_round_trip_keeps_its_start_and_way_home_and_its_destination_field():
    trip = _trip("road_trip", round_trip=True, ending_city="Durango, CO", ending_city_place_id="dur",
                 stops=[item("Dallas", "dal"), item("Durango", "dur"), item("Dallas", "dal")])
    located = {"dal": DALLAS, "dur": DURANGO}
    fields = road_trip_fields(trip, item("Albuquerque", "abq"), ALBUQUERQUE, located, 10)
    ids = [s["placeId"] for s in fields["stops"]]
    assert ids[0] == "dal" and ids[-1] == "dal" and "abq" in ids[1:-1]
    assert fields["stopsAlongWayPlaceIds"] == ["abq"]  # not the destination, not the way home


def test_a_road_trip_built_from_the_forms_fields_and_one_at_its_stop_limit():
    trip = _trip("road_trip", starting_city="Dallas, TX", starting_city_place_id="dal", ending_city="Los Angeles, CA",
                 ending_city_place_id="la")
    fields = road_trip_fields(trip, item("Phoenix", "phx"), PHOENIX, {"dal": DALLAS, "la": LOS_ANGELES}, 10)
    assert [s["placeId"] for s in fields["stops"]] == ["dal", "phx", "la"]
    with pytest.raises(StopsInvalid):
        road_trip_fields(trip, item("Phoenix", "phx"), PHOENIX, {}, 2)


def test_the_cheapest_place_for_a_stop_skips_legs_it_cant_measure():
    assert cheapest_position([DALLAS, PHOENIX, LOS_ANGELES], ALBUQUERQUE) == 1
    assert cheapest_position([DALLAS, None, LOS_ANGELES], ALBUQUERQUE) == 3  # nothing measurable: the end


# --- Editing a trip: its whole list of extra places replaced (PUT /trips/{tripId}/places) ---

def _ids(fields: dict[str, Any], key: str = "stops") -> list[str]:
    return [s["placeId"] for s in fields[key]]


def test_a_destination_trips_extra_destinations_are_replaced_in_the_order_given():
    trip = _trip(primary_destination="Albuquerque, NM", additional_stops=["Phoenix, AZ", "Tucson, AZ"],
                 additional_stop_place_ids=["phx", "tus"], stops=[item("Albuquerque", "abq"), item("Phoenix", "phx"),
                                                                 item("Tucson", "tus")])
    fields = destination_places_fields(trip, [item("Santa Fe", "sf"), item("Tucson", "tus")], 10)
    assert fields["additionalStopPlaceIds"] == ["sf", "tus"]  # Phoenix removed, Santa Fe added
    assert fields["additionalStops"] == ["Santa Fe, USA", "Tucson, USA"]
    assert _ids(fields) == ["abq", "sf", "tus"]  # the main destination stays first


def test_a_destination_trip_can_lose_every_extra_destination():
    trip = _trip(primary_destination="Albuquerque, NM", additional_stops=["Phoenix, AZ"], additional_stop_place_ids=["phx"],
                 stops=[item("Albuquerque", "abq"), item("Phoenix", "phx")])
    fields = destination_places_fields(trip, [], 10)
    assert fields["additionalStopPlaceIds"] == [] and _ids(fields) == ["abq"]


def test_a_destination_trip_saved_from_the_form_alone_keeps_to_the_forms_fields():
    trip = _trip(primary_destination="Albuquerque, NM", primary_destination_place_id="abq")
    fields = destination_places_fields(trip, [item("Santa Fe", "sf")], 10)
    assert fields == {"additionalStops": ["Santa Fe, USA"], "additionalStopPlaceIds": ["sf"]}


@pytest.mark.parametrize("places", [
    [item("Albuquerque", "abq")],  # the main destination again
    [item("Santa Fe", "sf"), item("Santa Fe", "sf")],  # twice
])
def test_a_destination_trip_never_lists_a_place_twice(places):
    trip = _trip(primary_destination="Albuquerque, NM", primary_destination_place_id="abq")
    with pytest.raises(StopsInvalid):
        destination_places_fields(trip, places, 10)


def test_a_destination_trip_keeps_to_the_stop_limit():
    trip = _trip(primary_destination="Albuquerque, NM", primary_destination_place_id="abq")
    with pytest.raises(StopsInvalid):
        destination_places_fields(trip, [item("Santa Fe", "sf"), item("Taos", "taos")], 2)


def test_a_road_trips_stops_along_the_way_are_replaced_between_its_start_and_end():
    trip = _trip("road_trip", ending_city="Los Angeles, CA", ending_city_place_id="la",
                 stops=[item("Dallas", "dal"), item("Phoenix", "phx"), item("Los Angeles", "la")])
    fields = road_trip_places_fields(trip, [item("Albuquerque", "abq"), item("Flagstaff", "flg")], 10)
    assert _ids(fields) == ["dal", "abq", "flg", "la"]  # Phoenix removed, the others in the order given
    assert fields["stopsAlongWayPlaceIds"] == ["abq", "flg"]
    assert fields["stopsAlongWay"] == ["Albuquerque, USA", "Flagstaff, USA"]


def test_a_road_trip_can_lose_every_stop_along_the_way():
    trip = _trip("road_trip", ending_city="Los Angeles, CA", ending_city_place_id="la",
                 stops=[item("Dallas", "dal"), item("Phoenix", "phx"), item("Los Angeles", "la")])
    fields = road_trip_places_fields(trip, [], 10)
    assert _ids(fields) == ["dal", "la"] and fields["stopsAlongWayPlaceIds"] == []


def test_a_round_trip_keeps_its_destination_and_way_home():
    trip = _trip("road_trip", round_trip=True, ending_city="Durango, CO", ending_city_place_id="dur",
                 stops=[item("Dallas", "dal"), item("Durango", "dur"), item("Dallas", "dal")])
    fields = road_trip_places_fields(trip, [item("Albuquerque", "abq")], 10)
    assert _ids(fields) == ["dal", "abq", "dur", "dal"]
    assert fields["stopsAlongWayPlaceIds"] == ["abq"]


def test_a_round_trip_without_a_destination_comes_home():
    trip = _trip("road_trip", round_trip=True, stops=[item("Dallas", "dal"), item("Austin", "aus"), item("Dallas", "dal")])
    fields = road_trip_places_fields(trip, [item("Houston", "hou")], 10)
    assert _ids(fields) == ["dal", "hou", "dal"]


def test_a_road_trip_from_the_forms_fields():
    trip = _trip("road_trip", starting_city="Dallas, TX", starting_city_place_id="dal", ending_city="Los Angeles, CA",
                 ending_city_place_id="la", stops_along_way=["Phoenix, AZ"], stops_along_way_place_ids=["phx"])
    assert _ids(road_trip_places_fields(trip, [item("Albuquerque", "abq")], 10)) == ["dal", "abq", "la"]


@pytest.mark.parametrize("places", [
    [item("Dallas", "dal")],  # its start
    [item("Los Angeles", "la")],  # its end
    [item("Phoenix", "phx"), item("Phoenix", "phx")],
])
def test_a_road_trip_never_lists_a_place_twice(places):
    trip = _trip("road_trip", ending_city="Los Angeles, CA", ending_city_place_id="la",
                 stops=[item("Dallas", "dal"), item("Los Angeles", "la")])
    with pytest.raises(StopsInvalid):
        road_trip_places_fields(trip, places, 10)


def test_a_road_trip_keeps_to_the_stop_limit():
    trip = _trip("road_trip", ending_city="Los Angeles, CA", ending_city_place_id="la",
                 stops=[item("Dallas", "dal"), item("Los Angeles", "la")])
    with pytest.raises(StopsInvalid):
        road_trip_places_fields(trip, [item("Phoenix", "phx")], 2)
