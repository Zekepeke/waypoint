"""Acceptance: excluded locations, activity types, activities, hotel types and airlines.

Criteria covered:
- the preferences hold locations, activity types, hotels and flights to not suggest;
- trip creation is prefilled with them, and each trip can change them and switch flights and hotels off;
- excluded options don't appear in the trip plan (including the places a trip picks by itself);
- on the planning page, single activities can be excluded from the suggestions or the itinerary."""

from __future__ import annotations

import asyncio

from app.schemas.trips import TripCreate, TripPreferencesOut
from app.schemas.users import UserPreferences
from recommendation_system import engine
from recommendation_system.schemas import StopInput
from recommendation_system.search import PlacesToAvoid
from recommendation_system.search.suggested_places import suggest_places
from recommendation_system.tests.acceptance.conftest import NOW, put_preferences
from recommendation_system.tests.fakes.places import STADIUM_ID, FakePlacesClient, place_id_for
from recommendation_system.tests.helpers import make_request, road_trip_request, stop
from scheduling.trip_input_adapter import trip_json_to_generate_request


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


def planned(result) -> list:
    return [a for d in result.days for a in d.activities if a.place_id]


# ---- the account's "do not suggest" preferences ----


def test_a_profile_keeps_every_kind_of_exclusion():
    prefs = UserPreferences.model_validate({
        "excludedLocations": [{"placeId": "loc-1", "name": "Las Vegas"}],
        "excludedStyles": ["nightlife"],
        "excludedAccommodations": ["Hostel"],
        "excludedAirlines": ["Spirit Airlines"],
        "suggestHotels": False,
        "suggestTransport": False,
    })
    assert [p.name for p in prefs.excluded_locations] == ["Las Vegas"]
    assert prefs.excluded_styles == ["nightlife"] and prefs.excluded_accommodations == ["Hostel"]
    assert prefs.excluded_airlines == ["Spirit Airlines"]
    assert prefs.suggest_hotels is False and prefs.suggest_transport is False


def test_a_new_trip_takes_its_exclusions_and_switches_from_the_form():
    body = {
        "name": "LA", "tripType": "destination", "startDate": "2026-12-04", "endDate": "2026-12-08",
        "primaryDestination": "Los Angeles, CA", "primaryDestinationPlaceId": place_id_for("Los Angeles"),
        "stops": [{"placeId": place_id_for("Los Angeles"), "name": "Los Angeles"}],
        "preferences": {"budget": 1500, "excludedLocations": [{"placeId": "loc-1", "name": "Pasadena"}],
                        "excludedStyles": ["nightlife"], "excludedAccommodations": ["Motel"],
                        "excludedAirlines": ["Spirit Airlines"], "suggestHotels": False, "suggestTransport": False},
    }
    prefs = TripCreate.model_validate(body).preferences
    assert [p.name for p in prefs.excluded_locations] == ["Pasadena"] and prefs.excluded_styles == ["nightlife"]
    assert prefs.excluded_accommodations == ["Motel"] and prefs.excluded_airlines == ["Spirit Airlines"]
    assert not prefs.suggest_hotels and not prefs.suggest_transport


def test_a_trips_exclusions_can_be_changed_after_it_is_made(trip_api, trip_state):
    put_preferences(trip_api, excludedAccommodations=["Hostel", "Motel"], excludedAirlines=["Spirit Airlines"],
                    excludedActivities=[{"placeId": "p1", "name": "The Broad"}], suggestHotels=False)
    saved = trip_state.saved_preferences[-1]
    assert saved["excludedAccommodations"] == ["Hostel", "Motel"] and saved["excludedAirlines"] == ["Spirit Airlines"]
    assert saved["excludedActivities"][0]["name"] == "The Broad" and saved["suggestHotels"] is False


# ---- excluded options never appear in the plan ----


def test_an_excluded_location_leaves_out_everything_in_and_around_it(config):
    result = run(make_request(excludedPlaces=[{"placeId": STADIUM_ID, "name": "Spotify Camp Nou"}]), config)
    assert "Spotify Camp Nou" not in {a.name for a in planned(result)} and result.days


def test_an_excluded_activity_type_is_not_planned(config):
    result = run(make_request(excludedStyles=["sightseeing"]), config)
    sights = set(config.styles["sightseeing"].categories) - set(config.styles["museums"].categories)
    assert not [a for a in planned(result) if a.category in sights and not a.is_meal]


def test_an_excluded_activity_leaves_out_only_that_place(config):
    base = run(make_request(), config)
    target = next(a for a in planned(base) if not a.is_meal)
    request = make_request()
    request = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_activities": [StopInput(place_id=target.place_id, name=target.name)]})})
    result = run(request, config)
    assert target.place_id not in {a.place_id for a in planned(result)}
    assert target.place_id not in {r.place_id for r in result.recommendations}
    assert len(planned(result)) >= len(planned(base)) - 1  # nothing around it went with it


def test_activities_excluded_on_the_planning_page_reach_the_next_replan():
    from recommendation_system.tests.acceptance.conftest import trip_doc

    doc = trip_doc(preferences={"excludedActivities": [{"placeId": "osm_node_1", "name": "The Broad"}],
                                "excludedLocations": [{"placeId": "city-1", "name": "Pasadena"}]})
    doc.update(primaryDestinationPlaceId=place_id_for("Los Angeles"))
    request = trip_json_to_generate_request(doc)
    assert [p.place_id for p in request.preferences.excluded_activities] == ["osm_node_1"]
    assert [p.place_id for p in request.excluded_places] == ["city-1"]  # kept apart: only locations are areas


def test_activities_saved_by_older_trips_as_excluded_locations_no_longer_empty_the_area_around_them(config):
    """Compatibility: before activities had their own list they were saved as excluded locations. A single place
    there now covers its own grounds only (the stadium's 1.4 km), not a town's minimum span and buffer."""
    from recommendation_system import geo
    from recommendation_system.domain import LatLng

    stadium = LatLng(41.3809, 2.1228)
    result = run(make_request(excludedPlaces=[{"placeId": STADIUM_ID, "name": "Spotify Camp Nou"}]), config)
    where = {c.place.id: c.place.location for c in result.pool.candidates}
    kept = [geo.haversine_km(stadium, where[r.place_id]) for r in result.recommendations]
    assert all(km > 1.4 for km in kept) and any(km <= 1.4 + config.search.excluded_buffer_km for km in kept)


def test_a_city_the_traveler_excluded_is_never_added_on_the_way(config):
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    added = [s.name for s in run(request, config).stops][2:]
    assert "Phoenix" in added
    excluded = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_places": [StopInput(place_id="wd_phoenix", name="Phoenix")]})})
    assert "Phoenix" not in [s.name for s in run(excluded, config).stops]


def test_a_round_trip_never_comes_home_through_an_excluded_place(config):
    request = road_trip_request(stops=[stop("Dallas"), stop("Grand Canyon National Park")], roundTrip=True,
                                endDate="2026-11-12")
    anchor = run(request, config).stops[2].name
    assert anchor == "Carlsbad Caverns National Park"
    excluded = request.model_copy(update={"preferences": request.preferences.model_copy(update={
        "excluded_places": [StopInput(place_id="x", name=anchor)]})})
    assert anchor not in [s.name for s in run(excluded, config).stops]


def test_excluded_places_are_not_suggested_as_stops_to_add(config):
    from recommendation_system.domain import LatLng

    stops = [LatLng(32.7767, -96.797), LatLng(34.0522, -118.2437)]
    client = FakePlacesClient(config)
    first = asyncio.run(suggest_places("road_trip", stops, client, config))[0].place.name
    again = asyncio.run(suggest_places("road_trip", stops, client, config,
                                       excluded=PlacesToAvoid.of([StopInput(place_id="x", name=first)])))
    assert first not in [s.place.name for s in again]


# ---- excluding an activity on the planning page ----


def test_an_activity_excluded_without_replanning_is_not_suggested_again(trip_api, trip_state, monkeypatch):
    """Excluding saves it to the list (no replan); the plan as read leaves it out of the suggestions from then on."""
    from recommendation_system.api import service
    from recommendation_system.schemas import Recommendation, TripPlanResponse

    def rec(pid: str, name: str) -> Recommendation:
        return Recommendation.model_validate({
            "placeId": pid, "name": name, "location": {"lat": 34.05, "lng": -118.25}, "category": "museum",
            "score": 3, "scoreBreakdown": {}, "reasons": [], "status": "suggested", "rank": 1, "segment": "stop:0",
            "fetchedAt": "2026-10-01T00:00:00Z"})

    async def plan(*_: object, **__: object) -> TripPlanResponse:
        return TripPlanResponse(trip_id="trip-1", status="complete", suggestions=[rec("p1", "The Broad"),
                                                                                    rec("p2", "LACMA")])

    monkeypatch.setattr(service, "get_plan_for_trip", plan)
    assert {s["name"] for s in trip_api.get("/trips/trip-1/plan").json()["suggestions"]} == {"The Broad", "LACMA"}
    put_preferences(trip_api, excludedActivities=[{"placeId": "p1", "name": "The Broad"}])
    assert [s["name"] for s in trip_api.get("/trips/trip-1/plan").json()["suggestions"]] == ["LACMA"]


def test_bare_names_left_in_excluded_activities_by_an_early_draft_still_read():
    prefs = TripPreferencesOut.model_validate({"excludedActivities": ["The Broad", {"placeId": "p1", "name": "LACMA"}]})
    assert [p.name for p in prefs.excluded_activities] == ["LACMA"]
