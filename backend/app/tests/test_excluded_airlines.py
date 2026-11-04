"""Airlines the traveler avoids are left out of every flight shown, stored ones included; avoided hotel kinds and
single excluded activities are saved and planned around."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.schemas.flights import FlightRouteResponse, FlightRouteResult, SideTripFlights, SideTripLeg
from app.schemas.hotels import HotelOption, HotelSearchResponse
from app.schemas.trips import TripMember, TripOut, TripPreferencesOut


def _flight(airline: str, number: str, connecting: str | None = None) -> FlightRouteResult:
    airport = {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.9}
    there = {"iata": "LAX", "name": "LAX", "latitude": 33.94, "longitude": -118.4}
    segments = [{"origin": airport, "destination": there, "airline": connecting, "flightNumber": number,
                 "departingAt": "2026-06-01T08:00", "arrivingAt": "2026-06-01T11:00", "duration": "4h"}] \
        if connecting else []
    return FlightRouteResult.model_validate({
        "originAirport": airport, "destinationAirport": there, "airline": airline, "flightNumber": number,
        "durationText": "4h", "stops": 0, "segments": segments})


def _route(*flights: FlightRouteResult) -> FlightRouteResponse:
    return FlightRouteResponse(has_flight=True, flight=flights[0], options=list(flights),
                               additional_suggestions=list(flights[1:]))


def test_an_avoided_airline_is_matched_however_it_is_written():
    united = _flight("United Airlines, Inc.", "UA1")
    assert united.flies_with(["United Airlines"]) and united.flies_with(["united"]) and united.flies_with(["UA"]) is False
    assert not _flight("Alaska Airlines", "AS1").flies_with(["American Airlines"])
    assert _flight("Delta", "DL1", connecting="American Airlines").flies_with(["American Airlines"])  # a connection
    assert not _flight("Air France", "AF1").flies_with(["Air Canada"])
    assert _flight("All Nippon Airways", "NH7").flies_with(["ANA"])  # as the trip form names it
    assert _flight("Delta Air Lines", "DL1").flies_with(["Delta"])


def test_a_chosen_flight_on_an_avoided_airline_is_replaced_by_the_next_option():
    route = _route(_flight("United Airlines", "UA1"), _flight("Delta Air Lines", "DL2"), _flight("United", "UA3"))
    shown = route.without_airlines(["United Airlines"])
    assert shown.has_flight and shown.flight.flight_number == "DL2"
    assert [o.flight_number for o in shown.options] == ["DL2"]
    assert [o.flight_number for o in route.options] == ["UA1", "DL2", "UA3"]  # the stored answer is whole


def test_with_only_avoided_airlines_there_is_no_flight_to_show():
    shown = _route(_flight("United Airlines", "UA1")).without_airlines(["United Airlines"])
    assert not shown.has_flight and shown.flight is None and "avoid" in (shown.fallback_reason or "")


def test_a_side_trip_only_avoided_airlines_fly_is_driven():
    legs = [SideTripLeg(index=0, kind="round_trip", origin="Paris", destination="Nice", depart_date="2026-06-03",
                        has_flight=True, flight=_flight("Air France", "AF1"), options=[_flight("Air France", "AF1")])]
    flights = SideTripFlights(mode="flight", legs=legs)
    assert flights.without_airlines([]).mode == "flight"
    driven = flights.without_airlines(["Air France"])
    assert driven.mode == "road" and not driven.legs[0].has_flight and driven.note


def _trip(**prefs: object) -> TripOut:
    return TripOut(
        id="trip-1", name="LA", trip_type="destination", start_date=date(2026, 6, 1), end_date=date(2026, 6, 4),
        is_round_trip=False, visibility="private", destination_summary="Los Angeles",
        preferences=TripPreferencesOut(budget=1500, **prefs),
        trip_members={"owner-1": TripMember(role="owner", joined_at=datetime.now(timezone.utc))},
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc),
        flight_route=_route(_flight("United Airlines", "UA1"), _flight("Delta Air Lines", "DL2")),
    )


def test_a_trip_shows_its_stored_flights_without_the_airlines_it_avoids():
    assert _trip().flight_route.flight.flight_number == "UA1"
    trip = _trip(excluded_airlines=["United Airlines"])
    assert trip.flight_route.flight.flight_number == "DL2" and len(trip.flight_route.options) == 1


def test_a_trip_saved_before_these_preferences_existed_still_reads():
    trip = TripOut.model_validate({**_trip().model_dump(by_alias=True), "preferences": {"budget": 1500}})
    assert trip.preferences.excluded_airlines == [] and trip.preferences.excluded_activities == []


def test_excluded_activities_reach_the_planner_apart_from_excluded_locations():
    from scheduling.trip_input_adapter import trip_json_to_generate_request

    trip = _trip(excluded_activities=[{"placeId": "osm_node_1", "name": "The Broad"}],
                 excluded_locations=[{"placeId": "city-1", "name": "Pasadena"}])
    data = trip.model_dump(by_alias=True)
    data.update(primaryDestination="Los Angeles, CA", primaryDestinationPlaceId="la-1")
    req = trip_json_to_generate_request(data)
    assert [p.place_id for p in req.preferences.excluded_activities] == ["osm_node_1"]
    assert [p.place_id for p in req.excluded_places] == ["city-1"]


def test_a_saved_stay_with_a_kind_of_place_now_avoided_is_searched_again():
    from app.services.hotels.fallback_provider import offers_excluded_kind

    def option(kind: str, name: str) -> HotelOption:
        return HotelOption(id=name, name=name, property_type=kind, price_per_night_usd=100, total_price_usd=100,
                           currency="USD", provider="osm_benchmark")

    resp = HotelSearchResponse(has_hotels=True, options=[option("motel", "Sunset Motel"), option("hotel", "Grand")])
    assert offers_excluded_kind(resp, ["Motel"]) and not offers_excluded_kind(resp, ["Hostel"])
    assert not offers_excluded_kind(resp, [])


def test_bare_names_saved_as_excluded_activities_are_dropped_not_an_error():
    prefs = TripPreferencesOut.model_validate({"excludedActivities": ["The Broad", {"placeId": "p1", "name": "LACMA"}]})
    assert [p.place_id for p in prefs.excluded_activities] == ["p1"]


def test_several_preferred_airlines_and_a_trip_saved_with_one_read_alike():
    from app.schemas.users import UserPreferences

    old = TripPreferencesOut.model_validate({"preferredAirline": "Delta Air Lines"})
    assert old.preferred_airlines == ["Delta Air Lines"]
    both = TripPreferencesOut.model_validate({"preferredAirlines": ["United Airlines", "Delta Air Lines"]})
    assert both.preferred_airline == "United Airlines"  # what searches still ask for first
    assert UserPreferences.model_validate({"preferredAirline": "Qantas"}).preferred_airlines == ["Qantas"]


def test_a_flight_on_a_preferred_airline_is_chosen_unless_the_traveler_picked_another():
    route = _route(_flight("Spirit Airlines", "NK1"), _flight("Delta Air Lines", "DL2"))
    assert route.for_traveler([], []).preferred_match is None
    # not picked: the preferred airline's flight is the one chosen, not a notice that it's there
    chosen = route.for_traveler(["Delta Air Lines", "United Airlines"], [])
    assert chosen.flight.flight_number == "DL2" and chosen.preferred_match == "chosen"
    assert [o.flight_number for o in chosen.options] == ["NK1", "DL2"]  # the options keep their order
    assert [o.preferred for o in chosen.options] == [False, True]
    # picked by the traveler: kept, and they're told a preferred one is there
    picked = route.model_copy(update={"picked": True}).for_traveler(["Delta Air Lines"], [])
    assert picked.flight.flight_number == "NK1" and picked.preferred_match == "available"
    assert route.for_traveler(["Spirit"], []).preferred_match == "chosen"
    none = route.for_traveler(["Qantas"], [])
    assert none.preferred_match == "none" and none.has_flight  # still shown, to swap or keep


def test_a_side_trip_leg_says_whether_its_flight_is_on_a_preferred_airline():
    legs = [SideTripLeg(index=0, kind="round_trip", origin="Paris", destination="Nice", depart_date="2026-06-03",
                        has_flight=True, flight=_flight("easyJet", "U21"),
                        options=[_flight("easyJet", "U21"), _flight("Air France", "AF7")])]
    shown = SideTripFlights(legs=legs).for_traveler(["Air France"], [])
    assert shown.legs[0].flight.flight_number == "AF7" and shown.legs[0].preferred_match == "chosen"
    legs[0].picked = True  # the traveler kept easyJet: told Air France is there
    kept = SideTripFlights(legs=legs).for_traveler(["Air France"], [])
    assert kept.legs[0].flight.flight_number == "U21" and kept.legs[0].preferred_match == "available"


def test_the_first_preferred_airline_with_a_flight_is_the_one_chosen():
    route = _route(_flight("Spirit Airlines", "NK1"), _flight("United Airlines", "UA3"), _flight("Delta Air Lines", "DL2"))
    assert route.for_traveler(["Delta Air Lines", "United Airlines"], []).flight.flight_number == "DL2"
    assert route.for_traveler(["Qantas", "United Airlines"], []).flight.flight_number == "UA3"


def test_with_flight_suggestions_off_no_flight_is_shown_even_one_found_before():
    trip = _trip(suggest_transport=False)
    assert trip.flight_route is not None and not trip.flight_route.has_flight
    assert "off" in (trip.flight_route.fallback_reason or "")


def test_an_activity_taken_out_after_the_plan_was_made_is_not_suggested_again():
    from recommendation_system.api.service import without_left_out
    from recommendation_system.schemas import Recommendation

    def rec(pid: str, name: str, wikidata: str | None = None) -> Recommendation:
        return Recommendation.model_validate({
            "placeId": pid, "name": name, "location": {"lat": 0, "lng": 0}, "category": "museums", "score": 1,
            "scoreBreakdown": {}, "reasons": [], "status": "suggested", "rank": 1, "segment": "stop:0",
            "fetchedAt": "2026-10-01T00:00:00Z",
            "wikidata": wikidata})

    places = [rec("p1", "The Broad"), rec("p2", "LACMA", "Q1"), rec("p3", "Getty Center")]
    left_out = TripPreferencesOut.model_validate({"excludedActivities": [
        {"placeId": "p1", "name": "The Broad"}, {"placeId": "Q1", "name": "Los Angeles County Museum of Art"}]})
    assert [r.name for r in without_left_out(places, left_out.excluded_activities)] == ["Getty Center"]
