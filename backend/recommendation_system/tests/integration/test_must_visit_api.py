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
    stored: list[MustVisitPlace] = []  # the trip's own must-visit list, which is what generation plans
    monkeypatch.setattr("app.repositories.trips.get_trip",
                        lambda db, trip_id: owned_trip(trip_id).model_copy(update={"must_visit": list(stored)}))
    monkeypatch.setattr(service.versions, "bump_version", lambda db, trip_id, updated_by, fields=None: 1)

    async def fake_places():
        yield FakePlacesClient()

    app.dependency_overrides[dependencies.require_profile] = lambda: PROFILE
    app.dependency_overrides[dependencies.optional_profile] = lambda: PROFILE
    app.dependency_overrides[get_db] = lambda: None
    app.dependency_overrides[get_places_client] = fake_places
    client = TestClient(app)
    client.stored = stored  # type: ignore[attr-defined]
    yield client
    app.dependency_overrides.clear()


def keep(api: TestClient, *names: str) -> None:
    """Make these (and only these) the trip's stored must-visit places."""
    api.stored[:] = [  # type: ignore[attr-defined]
        MustVisitPlace(place_id=poi_id(n), name=n, added_by="uid-9") for n in names]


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


def generate(api: TestClient, body=GENERATE):
    return api.post("/trips/trip-1/generate?expectedVersion=0", json=body)


def test_generate_plans_must_visits(api):
    keep(api, "Llibreria Petita")
    res = generate(api)
    assert res.status_code == 200, res.text
    acts = [a for d in res.json()["days"] for a in d["activities"]]
    assert any(a["name"] == "Llibreria Petita" and a["mustVisit"] for a in acts)


def test_generate_with_an_outside_must_visit_plans_the_rest_and_says_why(api):
    """Was a 422 MUST_VISIT_OUTSIDE_TRIP (which also failed everyone else's plan). Now: 200, a real plan (not the
    baseline fallback), the place unscheduled with a reason, and a 'Couldn't fit' warning. Adding it is still
    a 422 (see test_adding_a_place_off_the_trip_is_422)."""
    keep(api, "Eiffel Tower")
    res = generate(api)
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["mustVisitResults"] == [{
        "placeId": poi_id("Eiffel Tower"), "name": "Eiffel Tower", "status": "unscheduled",
        "reason": "outside_trip", "reasonText": "It's outside the area this trip covers.", "plannedPlaceId": None}]
    assert not any("Baseline" in w for w in body["warnings"]) and body["days"]
    assert any(w.startswith("Couldn't fit Eiffel Tower") for w in body["warnings"])


def test_generate_reports_a_mix_and_regenerating_replaces_the_results(api):
    keep(api, "Llibreria Petita", "Eiffel Tower")
    first = generate(api).json()
    assert [(r["name"], r["status"]) for r in first["mustVisitResults"]] == [
        ("Llibreria Petita", "scheduled"), ("Eiffel Tower", "unscheduled")]
    assert first["mustVisitResults"][0].get("reason") is None
    assert first["mustVisitResults"][0]["plannedPlaceId"] == poi_id("Llibreria Petita")
    keep(api, "Llibreria Petita")
    second = generate(api).json()
    assert [(r["name"], r["status"]) for r in second["mustVisitResults"]] == [("Llibreria Petita", "scheduled")]
    activity = next(a for d in second["days"] for a in d["activities"] if a["name"] == "Llibreria Petita")
    assert activity["mustVisit"] is True


def test_the_trips_stored_list_is_the_only_one_planned(api):
    """A list in the request body can't add a place the trip doesn't have (a removed one coming back), and can't
    hide one it does have."""
    keep(api, "Llibreria Petita")
    res = generate(api, {**GENERATE, "mustVisit": [{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"}]})
    assert res.status_code == 200, res.text
    assert [r["name"] for r in res.json()["mustVisitResults"]] == ["Llibreria Petita"]
    keep(api)
    res = generate(api, {**GENERATE, "mustVisit": [{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"}]})
    assert res.json()["mustVisitResults"] == []
    assert not any(a["mustVisit"] for d in res.json()["days"] for a in d["activities"])


def test_a_place_added_after_a_search_was_stored_is_searched_and_planned_next_time(api):
    keep(api)
    first = generate(api).json()
    assert first["mustVisitResults"] == []
    keep(api, "Llibreria Petita")  # a member adds it; nothing regenerated yet
    second = generate(api).json()
    # The must-visits are part of what the search is fingerprinted on, so the stored search isn't reused for them.
    assert second["reusedSearchPool"] is False
    assert [(r["name"], r["status"]) for r in second["mustVisitResults"]] == [("Llibreria Petita", "scheduled")]
    assert any(a["name"] == "Llibreria Petita" for d in second["days"] for a in d["activities"])
    third = generate(api).json()  # nothing changed since: the search is reused, and the place stays planned
    assert third["reusedSearchPool"] is True
    assert [(r["name"], r["status"]) for r in third["mustVisitResults"]] == [("Llibreria Petita", "scheduled")]


def test_generation_plans_every_members_places_once_and_lists_what_cannot_fit(api):
    """Entries added by different members, one place stored twice (two members added it before duplicates were
    refused), and one place off the trip: one result per place, the scheduled ones flagged, and the rest with why."""
    def entry(name, who):
        return MustVisitPlace(place_id=poi_id(name), name=name, added_by=who, added_by_username=who)

    api.stored[:] = [entry("Sagrada Família", "uid-1"), entry("Llibreria Petita", "uid-9"),
                     entry("Sagrada Família", "uid-3"), entry("Eiffel Tower", "uid-9")]
    body = generate(api).json()
    assert [(r["name"], r["status"], r["reason"]) for r in body["mustVisitResults"]] == [
        ("Sagrada Família", "scheduled", None), ("Llibreria Petita", "scheduled", None),
        ("Eiffel Tower", "unscheduled", "outside_trip")]
    assert body["mustVisitResults"][2]["reasonText"]
    flagged = {a["name"] for d in body["days"] for a in d["activities"] if a["mustVisit"]}
    assert flagged == {"Sagrada Família", "Llibreria Petita"}


def test_generation_never_changes_the_must_visit_list(api, monkeypatch):
    writes = []
    monkeypatch.setattr(rec_router.trips_repo, "set_must_visit", lambda *a, **k: writes.append(a))
    monkeypatch.setattr(rec_router.trips_repo, "add_must_visit", lambda *a, **k: writes.append(a))
    monkeypatch.setattr(rec_router.trips_repo, "remove_must_visit", lambda *a, **k: writes.append(a))
    keep(api, "Eiffel Tower")
    generate(api)
    assert writes == []


def test_a_search_left_out_a_place_is_remembered_when_the_search_is_reused(api):
    keep(api, "Eiffel Tower")
    generate(api)
    again = generate(api).json()
    assert again["reusedSearchPool"] is True
    assert [(r["status"], r["reason"]) for r in again["mustVisitResults"]] == [("unscheduled", "outside_trip")]


def test_a_search_stored_before_ids_were_kept_is_searched_again_when_it_has_must_visits(api):
    keep(api, "Sagrada Família")
    generate(api)
    latest = service.repo.load_latest(None, "trip-1")
    del latest["mustVisitPlaceIds"], latest["mustVisitSkips"], latest["mustVisitResults"]  # as stored before Story 13
    latest["request"] = {"mustVisit": [{"placeId": poi_id("Sagrada Família")}]}  # FakeStore doesn't keep the request
    again = generate(api).json()
    assert again["reusedSearchPool"] is False
    assert [r["status"] for r in again["mustVisitResults"]] == ["scheduled"]


def test_a_plan_generated_before_results_were_kept_still_loads_with_none():
    from datetime import datetime, timezone

    old = {"generatedAt": datetime(2026, 9, 1, tzinfo=timezone.utc), "status": "complete", "warnings": ["w"],
           "stops": [], "legs": []}  # no mustVisitResults, as stored before this story
    assert service.plan_response("trip-1", old, [], []).must_visit_results == []
    assert service.plan_response("trip-1", None, [], []).must_visit_results == []
    kept = service.plan_response("trip-1", {**old, "mustVisitResults": [
        {"placeId": "a", "name": "A", "status": "unscheduled", "reason": "no_room", "reasonText": "No day had room for it."}]}, [], [])
    assert [(r.place_id, r.reason) for r in kept.must_visit_results] == [("a", "no_room")]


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
    saved["trip"] = trip(role="editor", extra_owner="uid-8",
                         must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-9"}])
    res = api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []})
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_your_must_visit"
    assert len(saved["trip"].must_visit) == 1


def test_put_lets_the_owner_drop_a_place_someone_else_added(api, saved):
    saved["trip"] = trip(must_visit=[{"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-9"}])
    assert api.put("/trips/trip-1/must-visit?expectedVersion=0", json={"mustVisit": []}).status_code == 200
    assert saved["trip"].must_visit == []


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


def test_the_owner_removes_a_place_someone_else_added(api, saved):
    saved["trip"] = trip(must_visit=[{"id": "theirs", "placeId": poi_id("Quimet & Quimet"), "name": "Quimet",
                                      "addedBy": "uid-9"}])
    assert api.delete("/trips/trip-1/must-visit/theirs").status_code == 200
    assert saved["trip"].must_visit == []


def test_only_the_person_who_added_a_place_removes_it(api, saved):
    saved["trip"] = trip(role="editor", extra_owner="uid-8", must_visit=[
        {"id": "mine", "placeId": poi_id("Sagrada Família"), "name": "Sagrada Família", "addedBy": "uid-1"},
        {"id": "theirs", "placeId": poi_id("Quimet & Quimet"), "name": "Quimet", "addedBy": "uid-9"},
    ])
    denied = api.delete("/trips/trip-1/must-visit/theirs")
    assert denied.status_code == 403 and denied.json()["error"]["code"] == "not_your_must_visit"
    assert api.delete("/trips/trip-1/must-visit/mine").status_code == 200
    assert [m.id for m in saved["trip"].must_visit] == ["theirs"]
    assert api.delete("/trips/trip-1/must-visit/mine").status_code == 200  # already gone: not an error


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
