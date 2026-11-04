"""POST /locations/must-visit/*, must-visits on POST /trips/{id}/generate, and PUT/POST/DELETE/GET /trips/{id}/must-visit."""

from datetime import datetime, timezone
from typing import Any, Iterator, Optional

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.schemas.trips import MustVisitPlace, TripOut
from app.schemas.users import UserOut
from app.services import must_visit_rules as rules
from recommendation_system.api import router as rec_router
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.tests.fakes.places import KNOWN_POIS, FakePlacesClient, place_id_for, poi_id
from recommendation_system.tests.helpers import stop
from recommendation_system.tests.integration.test_api import FakeStore, owned_trip

PROFILE = UserOut(uid="uid-1", username="ryan_s", email="uid-1@example.com", auth_provider="password",
                  created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)

BARCELONA = {"tripType": "destination", "stops": [stop("Barcelona")]}
DALLAS_DURANGO = {"tripType": "road_trip", "stops": [stop("Dallas"), stop("Durango")], "detourKm": 15}


@pytest.fixture
def api(monkeypatch) -> Iterator[TestClient]:
    store = FakeStore()
    for name in ("save_generation", "load_latest", "load_recommendations"):
        monkeypatch.setattr(service.repo, name, getattr(store, name))
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: owned_trip(trip_id))
    monkeypatch.setattr(service.versions, "bump_version", lambda db, trip_id, updated_by: 1)

    async def fake_places():
        yield FakePlacesClient()

    app.dependency_overrides[dependencies.require_profile] = lambda: PROFILE
    app.dependency_overrides[dependencies.optional_profile] = lambda: PROFILE
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_places_client] = fake_places
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_search_lists_places_on_the_trip(api):
    res = api.post("/locations/must-visit/search", json={**BARCELONA, "q": "Sagrada"})
    assert res.status_code == 200, res.text
    body = res.json()
    assert [i["name"] for i in body["items"]] == ["Sagrada Família"]
    item = body["items"][0]
    assert item["placeId"] == poi_id("Sagrada Família") and item["hint"] == "In Barcelona"
    assert item["location"]["lat"] == pytest.approx(41.4036)


def test_search_explains_a_place_in_another_city(api):
    body = api.post("/locations/must-visit/search", json={**BARCELONA, "q": "Eiffel"}).json()
    assert body["items"] == []
    assert body["outside"][0]["name"] == "Eiffel Tower"
    assert "outside your trip" in body["outside"][0]["reason"]


def test_search_along_a_road_trip(api):
    ranch = api.post("/locations/must-visit/search", json={**DALLAS_DURANGO, "q": "Cadillac"}).json()
    assert ranch["items"][0]["hint"].startswith("Along the route")
    pier = api.post("/locations/must-visit/search", json={**DALLAS_DURANGO, "q": "Santa Monica"}).json()
    assert pier["items"] == [] and "from your route" in pier["outside"][0]["reason"]


@pytest.mark.parametrize("body", [
    {**BARCELONA, "q": "x"},  # too short
    {"tripType": "destination", "stops": [], "q": "Sagrada"},
    {"tripType": "road_trip", "stops": [stop("Dallas")], "q": "Cadillac"},
])
def test_search_rejects_a_bad_trip_or_query(api, body):
    assert api.post("/locations/must-visit/search", json=body).status_code == 422


def test_validate_rechecks_picks_after_the_destination_changes(api):
    """Free: it classifies the coordinates the picker already has, with no place lookups."""
    picked = [{"placeId": poi_id(n), "location": {"lat": lat, "lng": lng}}
              for n, _, _, lat, lng, _, _ in KNOWN_POIS if n in ("Sagrada Família", "Eiffel Tower")]
    res = api.post("/locations/must-visit/validate", json={"tripType": "destination", "stops": [stop("Paris")],
                                                           "places": picked})
    assert res.status_code == 200, res.text
    results = {r["placeId"]: r for r in res.json()["results"]}
    assert results[poi_id("Eiffel Tower")]["ok"] and results[poi_id("Eiffel Tower")]["hint"] == "In Paris"
    assert not results[poi_id("Sagrada Família")]["ok"] and "from Paris" in results[poi_id("Sagrada Família")]["reason"]


GENERATE = {"tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-03", "stops": [stop("Barcelona")]}


def test_generate_plans_must_visits(api):
    res = api.post("/trips/trip-1/generate?expectedVersion=0",
                   json={**GENERATE, "mustVisit": [{"placeId": poi_id("Llibreria Petita"), "name": "Llibreria Petita"}]})
    assert res.status_code == 200, res.text
    acts = [a for d in res.json()["days"] for a in d["activities"]]
    assert any(a["name"] == "Llibreria Petita" and a["mustVisit"] for a in acts)


def test_generate_with_an_outside_must_visit_is_422_not_a_fallback_plan(api):
    res = api.post("/trips/trip-1/generate?expectedVersion=0",
                   json={**GENERATE, "mustVisit": [{"placeId": poi_id("Eiffel Tower"), "name": "Eiffel Tower"}]})
    assert res.status_code == 422
    error = res.json()["error"]
    assert error["code"] == "MUST_VISIT_OUTSIDE_TRIP" and error["field"] == "mustVisit"
    assert "Eiffel Tower" in error["message"]


# ---- PUT /trips/{id}/must-visit ----


def trip(role: Optional[str] = "owner", must_visit: Optional[list[dict[str, Any]]] = None,
         extra_owner: Optional[str] = None) -> TripOut:
    members = {"uid-1": {"role": role, "joinedAt": NOW, "username": "ryan_s"}} if role else {"someone": {"role": "owner", "joinedAt": NOW}}
    if extra_owner:
        members[extra_owner] = {"role": "owner", "joinedAt": NOW, "username": "dylan_w"}
    return TripOut.model_validate({
        "id": "trip-1", "name": "BCN", "tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-03",
        "isRoundTrip": False, "visibility": "private", "destinationSummary": "Barcelona",
        "stops": [{"placeId": place_id_for("Barcelona"), "name": "Barcelona"}], "primaryDestination": "Barcelona",
        "preferences": {"budget": 1000}, "tripMembers": members, "mustVisit": must_visit or [],
        "createdAt": NOW, "updatedAt": NOW,
    })


@pytest.fixture
def saved(monkeypatch) -> dict[str, Any]:
    """The trip, with the repository's writes done in memory by the real ownership rules."""
    state: dict[str, Any] = {"trip": trip()}
    monkeypatch.setattr(rec_router.trips_repo, "get_trip", lambda db, trip_id: state["trip"])

    def stored() -> list[dict[str, Any]]:
        return [m.model_dump(by_alias=True) for m in state["trip"].must_visit]

    def members() -> dict[str, Any]:
        return rules.members_map(state["trip"].model_dump(by_alias=True))

    def commit(entries: list[dict[str, Any]]) -> TripOut:
        state["trip"] = TripOut.model_validate({**state["trip"].model_dump(by_alias=True), "mustVisit": entries})
        state["bumps"] = state.get("bumps", 0) + 1
        return state["trip"]

    def set_must_visit(db, trip_id, wanted, new_docs, caller_uid, expected_version, max_places):
        state["places"] = wanted
        return commit(rules.replace_list(stored(), wanted, new_docs, members(), caller_uid, max_places))

    def add_must_visit(db, trip_id, doc, caller_uid, max_places):
        return commit(rules.add_entry(stored(), doc, members(), max_places))

    def remove_must_visit(db, trip_id, ref, caller_uid):
        return commit(rules.remove_entry(stored(), ref, members(), caller_uid))

    for fn in (set_must_visit, add_must_visit, remove_must_visit):
        monkeypatch.setattr(rec_router.trips_repo, fn.__name__, fn)
    return state


def test_put_stores_must_visits_with_the_looked_up_details(api, saved):
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": [
        {"placeId": poi_id("Sagrada Família"), "name": "typed by the client", "addedBy": "spoofed"},
    ]})
    assert res.status_code == 200, res.text
    place = res.json()["mustVisit"][0]
    assert place["name"] == "Sagrada Família" and place["address"].endswith("Spain")
    assert place["addedBy"] == "uid-1" and place["addedByUsername"] == "ryan_s"
    assert place["id"] and place["addedAt"]
    assert place["location"]["lat"] == pytest.approx(41.4036)


def test_put_keeps_who_added_each_place(api, saved):
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-9"}])
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": [
        {"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"},
        {"placeId": poi_id("Quimet & Quimet"), "name": "Quimet & Quimet"},
    ]})
    assert [p["addedBy"] for p in res.json()["mustVisit"]] == ["uid-9", "uid-1"]


def test_put_cannot_drop_a_place_someone_else_added(api, saved):
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-9"}])
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []})
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_your_must_visit"
    assert len(saved["trip"].must_visit) == 1


def test_put_can_drop_your_own_and_an_old_entry_is_the_owners(api, saved):
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-1"}])
    assert api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []}).status_code == 200
    # No addedBy: the owner's. uid-1 is the owner here, so they can; an editor can't.
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"}])
    assert api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []}).status_code == 200
    saved["trip"] = trip(role="editor", must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"}],
                         extra_owner="uid-9")
    assert api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []}).status_code == 403


# ---- POST / DELETE / GET /trips/{id}/must-visit ----


def test_a_member_adds_a_place_and_it_shows_who_added_it(api, saved):
    res = api.post("/trips/trip-1/must-visit", json={"placeId": poi_id("Sagrada Família"), "name": "Sagrada"})
    assert res.status_code == 201, res.text
    place = res.json()["mustVisit"][0]
    assert (place["name"], place["addedBy"], place["addedByUsername"]) == ("Sagrada Família", "uid-1", "ryan_s")
    assert place["id"] and place["addedAt"]
    assert api.get("/trips/trip-1/must-visit").json()["mustVisit"][0]["id"] == place["id"]


def test_adding_a_place_that_is_on_the_list_is_400_naming_who_added_it(api, saved):
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família",
                                      "addedBy": "uid-9", "addedByUsername": "dylan_w"}])
    res = api.post("/trips/trip-1/must-visit", json={"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "must_visit_exists" and "Already added by dylan_w" in res.json()["error"]["message"]


def test_adding_a_place_off_the_trip_is_422(api, saved):
    res = api.post("/trips/trip-1/must-visit", json={"placeId": poi_id("Eiffel Tower"), "name": "Eiffel"})
    assert res.status_code == 422 and res.json()["error"]["code"] == "MUST_VISIT_OUTSIDE_TRIP"
    assert saved.get("bumps") is None


@pytest.mark.parametrize("role", [None, "viewer"])
def test_adding_needs_a_member(api, saved, role):
    saved["trip"] = trip(role=role)
    assert api.post("/trips/trip-1/must-visit", json={"placeId": poi_id("Sagrada Família"), "name": "x"}).status_code == 403


def test_only_the_person_who_added_a_place_removes_it(api, saved):
    saved["trip"] = trip(must_visit=[
        {"id": "mine", "placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-1"},
        {"id": "theirs", "placeId": poi_id("Quimet & Quimet"), "name": "Quimet", "addedBy": "uid-9"},
    ])
    denied = api.delete("/trips/trip-1/must-visit/theirs")
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "not_your_must_visit"
    assert api.delete("/trips/trip-1/must-visit/mine").status_code == 200
    assert [m.id for m in saved["trip"].must_visit] == ["theirs"]
    assert api.delete("/trips/trip-1/must-visit/mine").status_code == 200  # already gone: not an error


def test_the_owner_cannot_remove_someone_elses_place_either(api, saved):
    saved["trip"] = trip(must_visit=[{"id": "x1", "placeId": poi_id("Sagrada Família"), "name": "S", "addedBy": "uid-9"}])
    assert saved["trip"].trip_members["uid-1"].role == "owner"
    assert api.delete("/trips/trip-1/must-visit/x1").status_code == 403


def test_an_old_entry_without_an_id_is_removed_by_its_place_id(api, saved):
    place = poi_id("Sagrada Família")
    saved["trip"] = trip(must_visit=[{"placeId": place, "name": "Sagrada Família"}])  # stored before Story 13
    listed = api.get("/trips/trip-1/must-visit").json()["mustVisit"][0]
    assert listed["id"] == place and listed["addedBy"] == "uid-1"
    assert api.delete(f"/trips/trip-1/must-visit/{place}").status_code == 200
    assert saved["trip"].must_visit == []


def test_put_rejects_a_place_off_the_trip(api, saved):
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": [{"placeId": poi_id("Eiffel Tower"), "name": "Eiffel"}]})
    assert res.status_code == 422 and res.json()["error"]["code"] == "MUST_VISIT_OUTSIDE_TRIP"
    assert "places" not in saved


@pytest.mark.parametrize("role", [None, "viewer"])
def test_put_needs_an_owner_or_editor(api, saved, role):
    saved["trip"] = trip(role=role)
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []})
    assert res.status_code == 403


def test_put_caps_the_list(api, saved):
    too_many = [{"placeId": f"fake_{i}", "name": f"P{i}"} for i in range(100)]
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": too_many})
    assert res.status_code == 422 and res.json()["error"]["code"] == "MUST_VISIT_TOO_MANY"
