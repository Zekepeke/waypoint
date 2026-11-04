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
    find_stop,
    road_trip_fields,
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
