"""Changing a saved trip's pace, styles and off-path distance (PUT /trips/{tripId}/preferences, then generate):
what re-plans from the stored search, what searches again, and must-visits that always stay on the trip."""

import asyncio
from datetime import date, datetime, timezone

import pytest

from recommendation_system import engine
from recommendation_system.api import service
from recommendation_system.config import get_recommender_config
from recommendation_system.search import searched_activity_types
from recommendation_system.tests.fakes import places as fake_places
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request
from recommendation_system.tests.integration.test_fast_generation import MemoryStore

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
WIDE = ["museums", "food", "sightseeing"]


@pytest.fixture
def store(monkeypatch) -> MemoryStore:
    memory = MemoryStore()
    for name in ("save_generation", "load_latest", "load_days", "load_recommendations"):
        monkeypatch.setattr(service.repo, name, getattr(memory, name))
    return memory


def generate(request, client, config):
    return asyncio.run(service.generate_for_trip(None, "trip-1", request, client, config))


def searches(client: FakePlacesClient) -> int:
    return sum(1 for call in client.calls if call[0] in ("search_nearby", "search_landmarks"))


def with_styles(styles: list[str], **overrides):
    return make_request(preferences={"styles": styles, "pace": "moderate"}, **overrides)


def must(*names: str) -> list[dict[str, str]]:
    return [{"placeId": poi_id(n), "name": n} for n in names]


# ---- styles and pace: re-planned from the stored search when it covers them ----


def test_narrower_styles_replan_from_the_stored_search(store, config):
    generate(with_styles(WIDE), FakePlacesClient(config), config)
    client = FakePlacesClient(config)
    again = generate(with_styles(["museums"]), client, config)
    assert again.reused_search_pool and searches(client) == 0
    # Every activity the narrower plan picked matches it (or is one of the city's headline sights).
    recs = {r.place_id: r for r in store.load_recommendations(None, "trip-1")}
    picked = [recs[a.place_id] for d in again.days for a in d.activities if a.place_id and not a.is_meal]
    assert picked and all(r.score_breakdown["style"] > 0 or r.landmark for r in picked)


def test_a_style_needing_types_never_searched_searches_again(store, config):
    generate(with_styles(["museums"]), FakePlacesClient(config), config)
    wider = with_styles(["museums", "beaches"])
    assert not set(searched_activity_types(wider, config)) <= set(searched_activity_types(with_styles(["museums"]), config))
    client = FakePlacesClient(config)
    assert not generate(wider, client, config).reused_search_pool and searches(client) > 0


def test_going_back_to_styles_searched_before_still_reuses_the_search(store, config):
    generate(with_styles(WIDE), FakePlacesClient(config), config)
    generate(with_styles(["museums"]), FakePlacesClient(config), config)
    # The narrow re-plan kept the wide search's types on record, so widening back needs no new search.
    assert set(store.load_latest(None, "trip-1")["searchedActivityTypes"]) == set(
        searched_activity_types(with_styles(WIDE), config))
    client = FakePlacesClient(config)
    assert generate(with_styles(WIDE), client, config).reused_search_pool and searches(client) == 0


def test_a_new_pace_replans_from_the_stored_search_and_keeps_must_visits(store, config):
    generate(make_request(mustVisit=must("Llibreria Petita")), FakePlacesClient(config), config)
    client = FakePlacesClient(config)
    relaxed = make_request(preferences={"styles": WIDE, "pace": "relaxed"}, mustVisit=must("Llibreria Petita"))
    again = generate(relaxed, client, config)
    assert again.reused_search_pool and searches(client) == 0
    assert "Llibreria Petita" in {a.name for d in again.days for a in d.activities if a.must_visit}
    limit = config.pace["relaxed"].activities_per_day
    assert all(sum(1 for a in d.activities if not a.is_meal and not a.must_visit) <= limit for d in again.days)


def test_must_visits_past_the_paces_limit_are_kept_with_a_note(config, fake_client):
    names = ("Sagrada Família", "Park Güell", "Casa Batlló", "Llibreria Petita", "Monestir de Sant Cugat")
    req = make_request(endDate="2026-11-02", preferences={"styles": ["museums"], "pace": "relaxed"},
                       mustVisit=must(*names))
    result = asyncio.run(engine.generate(req, fake_client, config, now=NOW))
    assert set(names) <= {a.name for d in result.days for a in d.activities if a.must_visit}
    note = next(w for w in result.warnings if w.startswith("Day 1 has"))
    assert "must-visit" in note and "relaxed" in note and "all kept" in note


# ---- off-path distance: must-visits picked under a wider one stay ----


@pytest.fixture
def montserrat(monkeypatch) -> str:
    """A sight 36 km from Barcelona: on a trip that goes 10+ km past the city, not on one that stays in it."""
    entry = ("Monestir de Montserrat", "osm_W9000099", None, 41.5934, 1.8377, "church", "Montserrat, Spain")
    monkeypatch.setattr(fake_places, "KNOWN_POIS", fake_places.KNOWN_POIS + [entry])
    return entry[0]


def test_narrowing_the_distance_keeps_must_visits_picked_under_the_wider_one(config, fake_client, montserrat):
    def request(**prefs):
        return make_request(preferences={"styles": WIDE, **prefs}, mustVisit=must(montserrat))

    # Picked when the trip went 20 km out; on a trip that stays in the city it isn't on the trip: the plan is made
    # without it and reports it as outside the trip (it used to fail the whole generation)...
    wide = asyncio.run(engine.generate(request(detourKm=20), fake_client, config, now=NOW))
    assert [(r.name, r.status) for r in wide.must_visit_results] == [(montserrat, "scheduled")]
    narrow = asyncio.run(engine.generate(request(detourKm=0), FakePlacesClient(config), config, now=NOW))
    assert [(r.name, r.status, r.reason) for r in narrow.must_visit_results] == [
        (montserrat, "unscheduled", "outside_trip")]
    assert montserrat not in {a.name for d in narrow.days for a in d.activities}
    # ...unless it was picked under the wider range, which the preferences endpoint records.
    result = asyncio.run(engine.generate(request(detourKm=0, mustVisitDetourKm=20), FakePlacesClient(config), config,
                                         now=NOW))
    assert montserrat in {a.name for d in result.days for a in d.activities if a.must_visit}
    # Suggestions still follow the narrower distance: nothing else from 36 km out.
    others = [r for r in result.recommendations if not r.must_visit and r.status != "below_threshold"]
    assert all(r.distance_from_center_km is None or r.distance_from_center_km < 30 for r in others)


# ---- PUT /trips/{tripId}/preferences ----


def _trip(role: str = "owner", trip_type: str = "destination", **prefs):
    from app.schemas.trips import TripOut

    return TripOut.model_validate({
        "id": "trip-1", "name": "Barcelona", "tripType": trip_type, "startDate": date(2026, 11, 2),
        "endDate": date(2026, 11, 4), "isRoundTrip": False, "visibility": "private",
        "destinationSummary": "Barcelona", "preferences": prefs, "createdAt": NOW, "updatedAt": NOW,
        "tripMembers": {"uid-1": {"role": role, "joinedAt": NOW}},
        "mustVisit": [{"placeId": "osm_W9000099", "name": "Monestir de Montserrat"}],
    })


@pytest.fixture
def api(monkeypatch):
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.users import UserOut
    from recommendation_system.api import router as plan_router

    user = UserOut(uid="uid-1", username="ryan_s", email="uid-1@example.com", auth_provider="password",
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    saved: dict[str, object] = {}
    trip = {"value": _trip()}

    def set_preferences(db, trip_id, changes, expected_version, updated_by):
        saved.update(changes)
        return trip["value"]

    monkeypatch.setattr(plan_router.trips_repo, "get_trip", lambda db, trip_id: trip["value"])
    monkeypatch.setattr(plan_router.trips_repo, "set_preferences", set_preferences)
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: None
    client = TestClient(app)
    client.saved, client.trip = saved, trip  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


def test_only_owners_and_editors_change_preferences(api):
    api.trip["value"] = _trip("viewer")
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json={"pace": "relaxed"}).status_code == 403
    assert api.saved == {}
    api.trip["value"] = _trip("editor")
    res = api.put("/trips/trip-1/preferences?expectedVersion=0", json={"pace": "relaxed", "styles": ["museums", "food"]})
    assert res.status_code == 200, res.text
    assert api.saved == {"pace": "relaxed", "styles": ["museums", "food"], "tripStyles": ["museums", "food"]}


@pytest.mark.parametrize("body", [{}, {"styles": []}, {"styles": ["skydiving"]}, {"pace": "frantic"}])
def test_bad_preferences_are_rejected(api, body):
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json=body).status_code == 422
    assert api.saved == {}


def test_a_distance_outside_the_trip_types_range_is_rejected(api):
    res = api.put("/trips/trip-1/preferences?expectedVersion=0", json={"detourKm": 45})  # destination trips: 0 - 30 km
    assert res.status_code == 422 and res.json()["error"]["code"] == "PREFERENCES_INVALID"
    assert api.saved == {}


def test_narrowing_the_distance_records_the_range_must_visits_were_picked_under(api):
    api.trip["value"] = _trip(detourKm=20)
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json={"detourKm": 5}).status_code == 200
    assert api.saved["detourKm"] == 5 and api.saved["mustVisitDetourKm"] == 20

    api.saved.clear()
    api.trip["value"] = _trip(detourKm=5, mustVisitDetourKm=20)
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json={"detourKm": 2}).status_code == 200
    assert api.saved["mustVisitDetourKm"] == 20  # still the widest they were picked under

    api.saved.clear()
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json={"detourKm": 25}).status_code == 200
    assert api.saved["mustVisitDetourKm"] is None  # the new distance covers them again


def test_accommodations_and_airline_are_saved_and_the_airline_can_be_cleared(api):
    res = api.put("/trips/trip-1/preferences?expectedVersion=0", json={"accommodations": ["Hostel"], "preferredAirline": None})
    assert res.status_code == 200, res.text
    # the list of preferred airlines is cleared with it (a client sending only the one replaces the list)
    assert api.saved == {"accommodations": ["Hostel"], "preferredAirline": None, "preferredAirlines": []}


def test_several_preferred_airlines_are_saved_with_the_first_as_the_one(api):
    res = api.put("/trips/trip-1/preferences?expectedVersion=0",
                  json={"preferredAirlines": ["United Airlines", "Delta Air Lines", "United Airlines"]})
    assert res.status_code == 200, res.text
    assert api.saved == {"preferredAirlines": ["United Airlines", "Delta Air Lines"],
                         "preferredAirline": "United Airlines"}


def test_the_recorded_range_reaches_generation():
    from scheduling.trip_input_adapter import trip_json_to_generate_request

    trip = _trip(detourKm=5, mustVisitDetourKm=20).model_dump(by_alias=True)
    trip["stops"] = [{"placeId": "osm_R347950", "name": "Barcelona"}]
    prefs = trip_json_to_generate_request(trip).preferences
    assert prefs.detour_km == 5 and prefs.must_visit_detour_km == 20
    assert get_recommender_config().off_path.destination.max_km >= 20


def test_the_forms_other_answers_are_saved_so_editing_shows_them(api):
    body = {"activities": ["Hiking", "Museums"], "activityRequests": "A cooking class", "accommodationRequests": None,
            "dailyDrivingDistance": 250}
    res = api.put("/trips/trip-1/preferences?expectedVersion=0", json=body)
    assert res.status_code == 200, res.text
    assert api.saved == {"activities": ["Hiking", "Museums"], "activityRequests": "A cooking class",
                         "accommodationRequests": None, "dailyDrivingDistance": 250}
    assert api.put("/trips/trip-1/preferences?expectedVersion=0", json={"dailyDrivingDistance": 5000}).status_code == 422


def test_trip_creation_keeps_the_forms_other_answers():
    from app.schemas.trips import TripPreferencesInput, TripPreferencesOut

    stored = TripPreferencesInput.model_validate({
        "activities": ["Hiking"], "activityRequests": "Sunrise hike", "accommodationRequests": "Quiet room",
        "dailyDrivingDistance": 300,
    }).model_dump(by_alias=True, exclude_none=True)
    shown = TripPreferencesOut.model_validate(stored)
    assert (shown.activities, shown.activity_requests, shown.accommodation_requests, shown.daily_driving_distance) == (
        ["Hiking"], "Sunrise hike", "Quiet room", 300)


def test_suggest_hotels_and_suggest_transport_can_be_toggled(api):
    res = api.put("/trips/trip-1/preferences?expectedVersion=0", json={"suggestHotels": False, "suggestTransport": False})
    assert res.status_code == 200, res.text
    assert api.saved == {"suggestHotels": False, "suggestTransport": False}

