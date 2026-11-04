"""Acceptance: suggested flights and hotels.

Criteria covered:
- the preferences hold several preferred airlines and the kinds of places to stay (and those to avoid);
- the trip form offers airlines (destination trips) and accommodation types;
- the planning page shows a suggested flight and suggested hotels, and each can be swapped;
- flights not on a preferred airline say so and can be swapped; flights on an avoided airline never show;
- with flight suggestions off, no flight is searched, shown or priced;
- the cost tracker's figures can count every flight (the side trips' share is reported apart)."""

from __future__ import annotations

import asyncio
from typing import Any

import pytest

from app.schemas.flights import FlightRouteResponse, SideTripFlights, SideTripLeg
from app.schemas.trips import TripCreate, TripPreferencesOut
from app.schemas.users import UserPreferences
from app.services.hotels import fallback_provider
from app.services.hotels.fallback_provider import OsmHotelFallbackProvider, offers_excluded_kind, remember_lodgings
from app.services.hotels.stays import pick_hotel
from recommendation_system import engine
from recommendation_system.domain import LatLng
from recommendation_system.tests.acceptance.conftest import NOW, flight, flight_route, put_preferences
from recommendation_system.tests.fakes.places import FakePlacesClient, place_id_for
from recommendation_system.tests.helpers import make_request, stop


@pytest.fixture(autouse=True)
def _no_lodging_from_other_tests() -> None:
    fallback_provider._lodging_cache.clear()
    fallback_provider._lodging_in_flight.clear()


# ---- preferences and the trip form ----


def test_the_profile_holds_several_preferred_airlines_and_stay_types_to_prefer_and_avoid():
    prefs = UserPreferences.model_validate({
        "preferredAirlines": ["United Airlines", "Delta Air Lines"], "excludedAirlines": ["Spirit Airlines"],
        "accommodations": ["Hotel", "Bed & Breakfast"], "excludedAccommodations": ["Hostel"]})
    assert prefs.preferred_airlines == ["United Airlines", "Delta Air Lines"]
    assert prefs.preferred_airline == "United Airlines"  # what flight searches still ask for first
    assert prefs.accommodations == ["Hotel", "Bed & Breakfast"] and prefs.excluded_accommodations == ["Hostel"]


def test_profiles_and_trips_saved_with_one_airline_read_it_as_their_list():
    assert UserPreferences.model_validate({"preferredAirline": "Qantas"}).preferred_airlines == ["Qantas"]
    assert TripPreferencesOut.model_validate({"preferredAirline": "Qantas"}).preferred_airlines == ["Qantas"]


def test_a_destination_trip_is_made_with_its_airlines_and_stay_types():
    prefs = TripCreate.model_validate({
        "name": "LA", "tripType": "destination", "startDate": "2026-12-04", "endDate": "2026-12-08",
        "primaryDestination": "Los Angeles, CA", "primaryDestinationPlaceId": place_id_for("Los Angeles"),
        "stops": [{"placeId": place_id_for("Los Angeles"), "name": "Los Angeles"}],
        "preferences": {"budget": 1500, "preferredAirlines": ["Alaska Airlines", "Delta Air Lines"],
                        "accommodations": ["Boutique Inn"], "excludedAccommodations": ["Hostel"]},
    }).preferences
    assert prefs.preferred_airlines == ["Alaska Airlines", "Delta Air Lines"] and prefs.preferred_airline == "Alaska Airlines"
    assert prefs.accommodations == ["Boutique Inn"] and prefs.excluded_accommodations == ["Hostel"]


def test_the_preferred_airlines_are_saved_with_the_first_as_the_one(trip_api, trip_state):
    put_preferences(trip_api, preferredAirlines=["United Airlines", "Delta Air Lines"])
    assert trip_state.saved_preferences[-1] == {"preferredAirlines": ["United Airlines", "Delta Air Lines"],
                                                "preferredAirline": "United Airlines"}


# ---- the suggested flight, and swapping it ----


def test_the_planning_page_gets_the_suggested_flight_and_its_options(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Delta Air Lines", "DL1"), flight("United Airlines", "UA2"))
    res = trip_api.get("/trips/trip-1/flight-route").json()
    assert res["hasFlight"] and res["flight"]["flightNumber"] == "DL1"
    assert [o["flightNumber"] for o in res["options"]] == ["DL1", "UA2"]


def test_swapping_the_flight_saves_the_pick(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Delta Air Lines", "DL1"), flight("United Airlines", "UA2"))
    res = trip_api.put("/trips/trip-1/flight-route/select?expectedVersion=0", json={"optionIndex": 1})
    assert res.status_code == 200, res.text
    assert trip_state.doc["flightRoute"]["flight"]["flightNumber"] == "UA2"


def test_a_flight_on_the_preferred_airline_is_chosen_when_one_is_available(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Spirit Airlines", "NK1"), flight("Delta Air Lines", "DL2"))
    put_preferences(trip_api, preferredAirlines=["Delta Air Lines"])
    res = trip_api.get("/trips/trip-1/flight-route").json()
    assert res["flight"]["flightNumber"] == "DL2" and res["preferredMatch"] == "chosen"
    assert [o["preferred"] for o in res["options"]] == [False, True]


def test_a_flight_the_traveler_picked_is_kept_and_says_a_preferred_one_is_there(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Spirit Airlines", "NK1"), flight("Delta Air Lines", "DL2"))
    put_preferences(trip_api, preferredAirlines=["Delta Air Lines"])
    trip_api.put("/trips/trip-1/flight-route/select?expectedVersion=1", json={"optionIndex": 0})
    res = trip_api.get("/trips/trip-1/flight-route").json()
    assert res["flight"]["flightNumber"] == "NK1" and res["preferredMatch"] == "available"
    put_preferences(trip_api, version=2, preferredAirlines=["Qantas"])
    none = trip_api.get("/trips/trip-1/flight-route").json()
    assert none["preferredMatch"] == "none" and none["hasFlight"]  # still offered, with options to swap to


def test_flights_on_an_avoided_airline_never_show_and_picking_counts_the_rest(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Spirit Airlines", "NK1"), flight("Delta Air Lines", "DL2"),
                                                 flight("United Airlines", "UA3"))
    put_preferences(trip_api, excludedAirlines=["Spirit Airlines"])
    shown = trip_api.get("/trips/trip-1/flight-route").json()
    assert shown["flight"]["flightNumber"] == "DL2" and [o["flightNumber"] for o in shown["options"]] == ["DL2", "UA3"]
    trip_api.put("/trips/trip-1/flight-route/select?expectedVersion=1", json={"optionIndex": 1})
    assert trip_state.doc["flightRoute"]["flight"]["flightNumber"] == "UA3"  # the second one shown, not stored
    assert len(trip_state.doc["flightRoute"]["options"]) == 3  # every option found stays stored


def _side_trips(*options: dict[str, Any]) -> dict[str, Any]:
    leg = {"index": 0, "kind": "round_trip", "origin": "Los Angeles", "destination": "San Francisco",
           "departDate": "2026-12-06", "returnDate": "2026-12-08", "hasFlight": True, "flight": options[0],
           "options": list(options)}
    return {"mode": "flight", "signature": "sig", "legs": [leg]}


def test_swapping_a_side_trip_flight_saves_the_pick_with_the_trip(trip_api, trip_state):
    trip_state.doc["sideTripFlights"] = _side_trips(flight("Delta Air Lines", "DL7"), flight("Alaska Airlines", "AS8"))
    res = trip_api.put("/trips/trip-1/flights/side-trips/select?expectedVersion=0", json={"legIndex": 0, "optionIndex": 1})
    assert res.status_code == 200, res.text
    assert res.json()["legs"][0]["flight"]["flightNumber"] == "AS8" and res.json()["tripVersion"] == 1
    assert trip_state.doc["sideTripFlights"]["legs"][0]["flight"]["flightNumber"] == "AS8"  # kept for the next visit
    assert len(trip_state.doc["sideTripFlights"]["legs"][0]["options"]) == 2


def test_a_side_trip_pick_counts_only_the_flights_shown_and_needs_the_version(trip_api, trip_state):
    trip_state.doc["sideTripFlights"] = _side_trips(flight("Spirit Airlines", "NK1"), flight("Delta Air Lines", "DL2"),
                                                    flight("United Airlines", "UA3"))
    put_preferences(trip_api, excludedAirlines=["Spirit Airlines"])
    trip_api.put("/trips/trip-1/flights/side-trips/select?expectedVersion=1", json={"legIndex": 0, "optionIndex": 1})
    assert trip_state.doc["sideTripFlights"]["legs"][0]["flight"]["flightNumber"] == "UA3"
    assert trip_api.put("/trips/trip-1/flights/side-trips/select",
                        json={"legIndex": 0, "optionIndex": 0}).status_code == 400  # no version: refused
    assert trip_api.put("/trips/trip-1/flights/side-trips/select?expectedVersion=2",
                        json={"legIndex": 3, "optionIndex": 0}).status_code == 400  # no such leg


def test_a_side_trip_only_avoided_airlines_fly_is_driven_instead():
    leg = SideTripLeg(index=0, kind="round_trip", origin="Paris", destination="Nice", depart_date="2026-06-03",
                      has_flight=True, flight=flight("Air France", "AF1"), options=[flight("Air France", "AF1")])
    shown = SideTripFlights(mode="flight", legs=[leg]).for_traveler([], ["Air France"])
    assert shown.mode == "road" and shown.note and not shown.legs[0].has_flight


# ---- flight suggestions switched off ----


def test_with_flights_off_no_flight_is_shown_even_one_found_before(trip_api, trip_state):
    trip_state.doc["flightRoute"] = flight_route(flight("Delta Air Lines", "DL1"))
    trip_state.doc["preferences"]["suggestTransport"] = False
    res = trip_api.get("/trips/trip-1/flight-route").json()
    assert not res["hasFlight"] and "off" in res["fallbackReason"]
    assert trip_api.get("/trips/trip-1").json()["flightRoute"]["hasFlight"] is False


def test_with_flights_off_no_side_trip_flight_is_searched(trip_api, trip_state, monkeypatch):
    async def never(*_: Any, **__: Any) -> Any:
        raise AssertionError("searched for side-trip flights with flight suggestions off")

    monkeypatch.setattr("app.services.flights.side_trips.resolve_side_trips", never)
    trip_state.doc.update(stops=[{"placeId": "la", "name": "Los Angeles"}, {"placeId": "sd", "name": "San Diego"}])
    trip_state.doc["preferences"]["suggestTransport"] = False
    assert trip_api.get("/trips/trip-1/flights/side-trips").json()["legs"] == []


def test_with_flights_off_the_plan_prices_no_flights_not_even_the_side_trips(config):
    on = asyncio.run(engine.generate(make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08"),
                                     FakePlacesClient(config), config, now=NOW))
    assert on.budget.transport.side_trips_usd > 0  # reported apart, so a real fare home can't drop it
    off_request = make_request(stops=[stop("Barcelona"), stop("Paris")], endDate="2026-11-08",
                               preferences={"styles": ["museums", "food"], "suggestTransport": False})
    off = asyncio.run(engine.generate(off_request, FakePlacesClient(config), config, now=NOW))
    assert off.budget.transport.usd == 0 and off.budget.transport.kind == "none"


# ---- suggested hotels, and swapping them ----


class _Lodging:
    """A Geoapify stand-in answering lodging searches, counting them."""

    def __init__(self, names: list[tuple[str, float]]):
        from types import SimpleNamespace
        self.names, self.asked, self.ns = names, [], SimpleNamespace

    async def search(self, center, radius_km, categories, limit):
        self.asked.append(list(categories))
        return [self.ns(id=f"h{i}", name=n, types=["accommodation.hotel"], primary_type="hotel", address=None,
                        location=self.ns(lat=center.lat + km / 111.0, lng=center.lng))
                for i, (n, km) in enumerate(self.names)]


def _provider(names):
    provider = OsmHotelFallbackProvider(geoapify_key="key")
    geo = _Lodging(names)
    provider._open_data = lambda: type("C", (), {"geoapify": geo})()  # type: ignore[method-assign]
    return provider, geo


def test_each_stay_gets_suggested_hotels_with_one_chosen_and_others_to_swap_to():
    provider, _ = _provider([("Near Hotel", 0.5), ("Mid Hotel", 3.0), ("Other Hotel", 5.0)])
    resp = asyncio.run(provider.search_hotels("Los Angeles", "2026-12-04", "2026-12-08", 1, 34.05, -118.25))
    assert resp.has_hotels and len(resp.options) == 3
    assert resp.hotel.name in {o.name for o in resp.options}  # the nearest of its price tier, the rest to swap to
    assert resp.hotel.total_price_usd == pytest.approx(resp.hotel.price_per_night_usd * 4)  # the whole stay


def test_swapping_a_stays_hotel_changes_only_that_stay():
    from app.schemas.hotels import HotelOption, HotelSearchResponse, StayHotels

    def stay(day: str) -> StayHotels:
        options = [HotelOption(id=f"{day}-{n}", name=n, property_type="hotel", price_per_night_usd=100,
                               total_price_usd=100, currency="USD", provider="osm_benchmark") for n in ("A", "B")]
        return StayHotels(kind="road", name="Town", latitude=0, longitude=0, check_in_date=day, check_out_date=day,
                          nights=1, dates=[day], hotels=HotelSearchResponse(has_hotels=True, options=options,
                                                                            hotel=options[0]))
    saved = [stay("2026-12-04"), stay("2026-12-05")]
    picked = pick_hotel(saved, "2026-12-05", "road", "2026-12-05-B")
    assert [s.hotels.hotel.name for s in picked] == ["A", "B"]


def test_a_place_is_looked_up_in_one_request_with_preferred_and_everyday_kinds_together():
    provider, geo = _provider([("Pine Campground", 1.0), ("Main St Hotel", 2.0), ("Depot Inn", 3.0)])
    asyncio.run(provider.search_hotels("Pinewood", "2026-12-04", "2026-12-05", 1, 35.0, -103.0,
                                       accommodations=["Camping"]))
    assert len(geo.asked) == 1 and "camping.camp_site" in geo.asked[0] and "accommodation.hotel" in geo.asked[0]


def test_a_road_night_uses_the_hotels_the_plan_already_found_there():
    provider, geo = _provider([("Searched Hotel", 1.0)] * 5)
    found = [{"id": f"r{i}", "name": f"Route Motel {i}", "lat": 35.0 + i / 111.0, "lng": -103.0, "address": None,
              "types": ["lodging"], "primary_type": "motel"} for i in range(4)]
    assert remember_lodgings(LatLng(35.0, -103.0), found)
    resp = asyncio.run(provider.search_hotels("En route", "2026-12-05", "2026-12-06", 1, 35.0, -103.0))
    assert geo.asked == [] and {o.name for o in resp.options} == {f"Route Motel {i}" for i in range(4)}


def test_avoided_kinds_of_place_to_stay_are_never_offered():
    from app.schemas.hotels import HotelOption, HotelSearchResponse

    provider, _ = _provider([("Sunset Motel", 1.0), ("Plains Inn Hotel", 2.0)])
    resp = asyncio.run(provider.search_hotels("Tucumcari", "2026-12-04", "2026-12-05", 1, 35.0, -103.0,
                                              excluded_accommodations=["Motel"]))
    assert all(o.property_type != "motel" for o in resp.options)
    stale = HotelSearchResponse(has_hotels=True, options=[HotelOption(
        id="m", name="Sunset Motel", property_type="motel", price_per_night_usd=80, total_price_usd=80,
        currency="USD", provider="osm_benchmark")])
    assert offers_excluded_kind(stale, ["Motel"])  # a stay saved before is searched again without it


def test_the_hotels_are_looked_for_once_however_many_requests_ask_while_they_are_found(monkeypatch):
    from unittest.mock import MagicMock

    from app.schemas.hotels import TripStayHotels
    from app.services.hotels import stay_search

    calls = []

    async def find(*_: Any, **__: Any) -> TripStayHotels:
        calls.append(1)
        await asyncio.sleep(0.01)
        return TripStayHotels()

    async def nothing_pending(trip_id: str) -> bool:
        return False

    monkeypatch.setattr(stay_search, "find_stay_hotels", find)
    monkeypatch.setattr(stay_search.recommender_service, "wait_for_pending_save", nothing_pending)
    trip = MagicMock(id="trip-1")

    async def three() -> Any:
        return await asyncio.gather(*(stay_search.stay_hotels(None, trip, None, None, None) for _ in range(3)))

    asyncio.run(three())
    assert calls == [1]


def test_switching_hotels_off_means_no_hotels_are_looked_for(trip_api, trip_state):
    trip_state.doc["preferences"]["suggestHotels"] = False
    assert trip_api.get("/trips/trip-1/hotels/stays").json()["stays"] == []
