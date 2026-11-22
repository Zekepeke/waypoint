from datetime import datetime, timezone
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.tests.fakes.places import STADIUM_ID, FakePlacesClient
from recommendation_system.tests.helpers import stop

PROFILE = UserOut(uid="uid-1", username="ryan_s", email="uid-1@example.com", auth_provider="password",
                  created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))

BODY: dict[str, Any] = {
    "tripType": "destination",
    "startDate": "2026-11-02",
    "endDate": "2026-11-03",
    "stops": [stop("Barcelona")],
    "preferences": {"styles": ["museums", "food"], "pace": "relaxed"},
}


def owned_trip(trip_id: str = "trip-1", uid: str = "uid-1") -> TripOut:
    """A trip `uid` owns: what the access check reads before generate and the plan edits."""
    now = datetime(2026, 10, 1, tzinfo=timezone.utc)
    return TripOut.model_validate({
        "id": trip_id, "name": "BCN", "tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-03",
        "isRoundTrip": False, "visibility": "private", "destinationSummary": "Barcelona",
        "preferences": {"budget": 1000}, "tripMembers": {uid: {"role": "owner", "joinedAt": now}},
        "createdAt": now, "updatedAt": now,
    })


class FakeStore:
    """In-memory stand-in for repository.py's Firestore calls."""

    def __init__(self) -> None:
        self.saved: dict[str, dict[str, Any]] = {}

    def save_generation(self, db, trip_id, *, request, recommendations, days, metadata, generated_at) -> None:
        self.saved[trip_id] = {"recs": recommendations, "days": days,
                               "latest": {**metadata, "status": "complete", "generatedAt": generated_at}}

    def load_latest(self, db, trip_id):
        return self.saved.get(trip_id, {}).get("latest")

    def load_recommendations(self, db, trip_id):
        return self.saved[trip_id]["recs"]


@pytest.fixture
def client(monkeypatch) -> Iterator[tuple[TestClient, FakeStore, list[FakePlacesClient]]]:
    store = FakeStore()
    for name in ("save_generation", "load_latest", "load_recommendations"):
        monkeypatch.setattr(service.repo, name, getattr(store, name))
    clients: list[FakePlacesClient] = []
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: owned_trip(trip_id))
    monkeypatch.setattr(service.versions, "bump_version", lambda db, trip_id, updated_by, fields=None, label=None: 1)
    monkeypatch.setattr(service.history, "save_current", lambda db, trip_id: None)  # no trip history without Firestore

    async def fake_places():
        c = FakePlacesClient()
        clients.append(c)
        yield c

    app.dependency_overrides[dependencies.require_profile] = lambda: PROFILE
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_places_client] = fake_places
    yield TestClient(app), store, clients
    app.dependency_overrides.clear()


def test_generate_without_token_is_401():
    res = TestClient(app).post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_generate_returns_plan_and_stores_it(client):
    api, store, _ = client
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["tripId"] == "trip-1"
    assert [d["date"] for d in body["days"]] == ["2026-11-02", "2026-11-03"]
    assert body["counts"]["scheduled"] > 0
    assert body["reusedSearchPool"] is False
    assert all(s["status"] == "suggested" for s in body["suggestions"])
    assert len(store.saved["trip-1"]["recs"]) == body["counts"]["total"]


def _flying_trip(arrive_at: str) -> TripOut:
    """owned_trip, with the flight Waypoint found for it: Chicago to Barcelona, landing at `arrive_at`."""
    airport = lambda code: {"iata": code, "name": code, "latitude": 0, "longitude": 0}  # noqa: E731
    flight = {"originAirport": airport("ORD"), "destinationAirport": airport("BCN"), "airline": "Iberia",
              "flightNumber": "IB1", "durationText": "9h", "stops": 0, "priceUsd": 700,
              "segments": [{"origin": airport("ORD"), "destination": airport("BCN"), "airline": "Iberia",
                            "flightNumber": "IB1", "departingAt": "2026-11-01T22:00:00", "arrivingAt": arrive_at,
                            "duration": "9h"}]}
    trip = owned_trip().model_dump(by_alias=True)
    return TripOut.model_validate({**trip, "endDate": "2026-11-04",
                                   "flightRoute": {"hasFlight": True, "flight": flight, "options": [flight]}})


def test_the_plan_starts_after_the_trips_flight_lands(client, monkeypatch):
    api, _, _ = client
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: _flying_trip("2026-11-02T13:00:00"))
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "endDate": "2026-11-04"})
    assert res.status_code == 200, res.text
    first = res.json()["days"][0]
    assert first["activities"] and min(a["startTime"] for a in first["activities"]) >= "14:30"


def test_a_flight_that_lands_the_next_morning_makes_the_first_day_one_of_getting_there(client, monkeypatch):
    api, _, _ = client
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: _flying_trip("2026-11-03T08:55:00"))
    days = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "endDate": "2026-11-04"}).json()["days"]
    assert [d["kind"] for d in days] == ["transit", "explore", "departure"]
    assert days[0]["activities"] == []


def test_a_trips_flight_is_looked_for_before_its_first_plan(client, monkeypatch):
    api, _, _ = client
    looked: list[str] = []

    async def found_none(refresh, trip, caller, db):  # type: ignore[no-untyped-def]
        from app.schemas.flights import FlightRouteResponse

        looked.append(trip.id)
        return FlightRouteResponse(has_flight=False)

    monkeypatch.setattr("app.routers.trips._trip_flight_route", found_none)
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    assert res.status_code == 200 and looked == ["trip-1"]
    # A trip that already has its flight (or knows there's none) isn't searched again.
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: _flying_trip("2026-11-02T09:00:00"))
    api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    assert looked == ["trip-1"]


def test_changing_dates_reuses_the_stored_search(client):
    api, _, clients = client
    api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "endDate": "2026-11-04"})
    body = res.json()
    assert body["reusedSearchPool"] is True
    assert body["placesRequests"] == 0
    assert clients[-1].request_count == 0
    assert len(body["days"]) == 3


def test_refresh_search_forces_new_places_calls(client):
    api, _, clients = client
    api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "refreshSearch": True})
    assert res.json()["reusedSearchPool"] is False
    assert clients[-1].request_count > 0


@pytest.mark.parametrize("change", [
    {"tripType": "spaceship"},
    {"endDate": "2026-11-01"},
    {"stops": []},
    {"tripType": "road_trip"},  # needs 2+ stops
    {"preferences": {"styles": ["skydiving"]}},
    {"preferences": {"pace": "frantic"}},
])
def test_invalid_body_is_422_envelope(client, change):
    api, _, _ = client
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, **change})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "VALIDATION_ERROR"


def test_unknown_location_is_422_location_not_found(client):
    api, _, _ = client
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "stops": [{"placeId": "fake_nowhere", "name": "x"}]})
    assert res.status_code == 422
    assert res.json()["error"] == {"code": "LOCATION_NOT_FOUND", "message": res.json()["error"]["message"],
                                   "field": "stops"}


def test_a_business_is_not_a_trip_stop(client):
    api, _, _ = client
    res = api.post("/trips/trip-1/generate?expectedVersion=0",
                   json={**BODY, "stops": [{"placeId": STADIUM_ID, "name": "Barcelona"}]})
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "LOCATION_NOT_AN_AREA"


def test_stops_must_be_picked_places_not_free_text(client):
    api, _, _ = client
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json={**BODY, "stops": [{"query": "Barcelona"}]})
    assert res.status_code == 422


def test_autocomplete_offers_verified_areas(client):
    api, _, _ = client
    res = api.get("/locations/autocomplete", params={"q": "barc"})
    assert res.status_code == 200
    [option] = res.json()["items"]
    assert option == {"placeId": "fake_barcelona", "name": "Barcelona", "description": "Barcelona, Spain",
                      "types": ["city", "administrative"]}


def test_autocomplete_needs_a_token_and_two_characters(client):
    api, _, _ = client
    assert api.get("/locations/autocomplete", params={"q": "b"}).status_code == 422
    app.dependency_overrides.pop(dependencies.require_profile)
    assert api.get("/locations/autocomplete", params={"q": "barc"}).status_code == 401


def test_list_recommendations_filters_by_status(client):
    api, _, _ = client
    assert api.get("/trips/trip-1/recommendations").json()["error"]["code"] == "NOT_GENERATED"
    api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    items = api.get("/trips/trip-1/recommendations", params={"status": "suggested", "limit": 5}).json()["items"]
    assert len(items) == 5
    assert all(i["status"] == "suggested" for i in items)
    assert [i["rank"] for i in items] == sorted(i["rank"] for i in items)


def test_a_generated_plan_stores_the_styles_it_shows_with_the_trip(client, monkeypatch):
    api, store, _ = client
    bumped: list[dict] = []
    monkeypatch.setattr(service.versions, "bump_version",
                        lambda db, trip_id, updated_by, fields=None, label=None: bumped.append(fields or {}) or 1)
    res = api.post("/trips/trip-1/generate?expectedVersion=0", json=BODY)
    assert res.status_code == 200, res.text
    from recommendation_system.config import get_recommender_config
    from recommendation_system.trip_styles import derive_styles

    assert bumped[0]["derivedStyles"] == derive_styles(store.saved["trip-1"]["days"], get_recommender_config())
    assert bumped[0]["mapPoints"] and set(bumped[0]["mapPoints"][0]) == {"lat", "lng"}  # where it goes, for the map
