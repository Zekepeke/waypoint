"""The shared must-visit routes end to end on the Firestore emulator (Story 13): the real routes, role checks,
transactions and version bump, with a fake places service. Only login is faked.

The unit-level rules are in test_must_visit_repo.py and recommendation_system/tests/integration/test_must_visit_api.py;
this checks them through HTTP as different people on one trip."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app import dependencies
from app.main import app
from app.repositories import trips as trips_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut
from app.tests.conftest import make_user
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.tests.fakes.places import FakePlacesClient, place_id_for, poi_id

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
SAGRADA = {"placeId": poi_id("Sagrada Família"), "name": "Sagrada Família"}
PETITA = {"placeId": poi_id("Llibreria Petita"), "name": "Llibreria Petita"}


def code(res) -> str:
    return res.json()["error"]["code"]


@pytest.fixture
def team(emulator_db, api, unique_uid):
    """A Barcelona trip with an owner and two editors, and an outsider; `as_(name)` acts as that person."""
    async def fake_places():
        yield FakePlacesClient()

    app.dependency_overrides[get_places_client] = fake_places
    uids = {name: f"{name}-{unique_uid}" for name in ("owner", "ann", "bo", "out")}
    for name, uid in uids.items():
        emulator_db.collection("users").document(uid).set({
            "username": f"{name}_{unique_uid[-6:]}", "email": f"{name}@example.com", "authProvider": "password",
            "photoUrl": None, "createdAt": T0})
    owner = UserOut(uid=uids["owner"], username="owner_x", email="o@example.com", auth_provider="password", created_at=T0)
    payload = TripCreate(name="BCN", trip_type="destination", start_date=date(2026, 11, 2), end_date=date(2026, 11, 3),
                         primary_destination="Barcelona", preferences={"budget": 1000},
                         stops=[{"placeId": place_id_for("Barcelona"), "name": "Barcelona"}])
    trip_id = trips_repo.create_trip(emulator_db, caller=owner, payload=payload).id
    for name in ("ann", "bo"):
        batch = emulator_db.batch()
        write_member_added(batch, emulator_db.collection("trips").document(trip_id), uids[name],
                           {"userId": uids[name], "username": f"{name}_{unique_uid[-6:]}", "role": "editor",
                            "joinedAt": datetime.now(timezone.utc)}, datetime.now(timezone.utc))
        batch.commit()

    class Team:
        id = trip_id
        uid = uids
        suffix = unique_uid[-6:]

        def as_(self, name: str):
            api.as_user(make_user(uids[name]))
            # Routes open to viewers read the caller from the token themselves (optional_profile), which the
            # fixture's verify_token override doesn't reach: give it the same person.
            profile = UserOut(uid=uids[name], username=f"{name}_{unique_uid[-6:]}", email=f"{name}@example.com",
                              auth_provider="password", created_at=T0)
            app.dependency_overrides[dependencies.optional_profile] = lambda: profile
            return api

        def stored(self) -> list[dict]:
            return emulator_db.collection("trips").document(trip_id).get().to_dict().get("mustVisit") or []

    return Team()


def test_a_member_adds_a_place_and_it_is_attributed_to_them(team):
    res = team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    assert res.status_code == 201, res.text
    entry = res.json()["mustVisit"][0]
    assert (entry["addedBy"], entry["addedByUsername"]) == (team.uid["ann"], f"ann_{team.suffix}")
    assert entry["id"] and entry["addedAt"]
    # Every member sees it, with who added it.
    seen = team.as_("bo").get(f"/trips/{team.id}/must-visit").json()["mustVisit"]
    assert [(m["name"], m["addedByUsername"]) for m in seen] == [("Sagrada Família", f"ann_{team.suffix}")]


def test_the_response_version_is_current_so_the_next_edit_is_not_refused(team):
    version = team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA).json()["version"]
    removed = team.as_("ann").delete(f"/trips/{team.id}/must-visit/{team.stored()[0]['id']}").json()["version"]
    assert removed == version + 1
    assert team.as_("ann").put(f"/trips/{team.id}/name?expectedVersion={removed}", json={"name": "Barna"}).status_code == 200


def test_a_member_removes_their_own_but_not_a_colleagues_and_the_owner_removes_any(team):
    team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    team.as_("bo").post(f"/trips/{team.id}/must-visit", json=PETITA)
    ann_entry, bo_entry = (next(m for m in team.stored() if m["addedBy"] == team.uid[n]) for n in ("ann", "bo"))

    denied = team.as_("bo").delete(f"/trips/{team.id}/must-visit/{ann_entry['id']}")
    assert (denied.status_code, code(denied)) == (403, "not_your_must_visit")
    assert len(team.stored()) == 2

    assert team.as_("bo").delete(f"/trips/{team.id}/must-visit/{bo_entry['id']}").status_code == 200
    assert [m["name"] for m in team.stored()] == ["Sagrada Família"]

    assert team.as_("owner").delete(f"/trips/{team.id}/must-visit/{ann_entry['id']}").status_code == 200
    assert team.stored() == []


def test_a_duplicate_is_400_naming_who_added_it(team):
    team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    again = team.as_("bo").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    assert (again.status_code, code(again)) == (400, "must_visit_exists")
    assert f"Already added by ann_{team.suffix}" in again.json()["error"]["message"]
    assert len(team.stored()) == 1


def test_someone_not_on_the_trip_cannot_add_remove_replace_or_read(team):
    team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    entry_id = team.stored()[0]["id"]
    outsider = team.as_("out")
    attempts = [
        outsider.post(f"/trips/{team.id}/must-visit", json=PETITA),
        outsider.delete(f"/trips/{team.id}/must-visit/{entry_id}"),
        outsider.put(f"/trips/{team.id}/must-visit?expectedVersion=0", json={"mustVisit": []}),
        outsider.get(f"/trips/{team.id}/must-visit"),
    ]
    assert [(r.status_code, code(r)) for r in attempts] == [(403, "not_a_member")] * 4
    assert len(team.stored()) == 1


def test_removing_a_member_through_the_route_removes_their_places_and_only_theirs(team):
    team.as_("ann").post(f"/trips/{team.id}/must-visit", json=SAGRADA)
    team.as_("bo").post(f"/trips/{team.id}/must-visit", json=PETITA)
    res = team.as_("owner").delete(f"/trips/{team.id}/members/{team.uid['ann']}")
    assert res.status_code == 200
    assert [m["name"] for m in res.json()["mustVisit"]] == ["Llibreria Petita"]
    assert [m["addedBy"] for m in team.stored()] == [team.uid["bo"]]


# --- Editing a trip's extra places (PUT /trips/{tripId}/places), on the same trip ---

def test_an_editor_replaces_the_trips_extra_destinations_and_a_stranger_cant(team):
    version = team.as_("owner").get(f"/trips/{team.id}").json()["version"]
    places = [{"placeId": place_id_for("Girona"), "name": "Girona"}, {"placeId": place_id_for("Sitges"), "name": "Sitges"}]
    res = team.as_("ann").put(f"/trips/{team.id}/places?expectedVersion={version}", json={"places": places})
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["additionalStopPlaceIds"] == [place_id_for("Girona"), place_id_for("Sitges")]
    assert [s["name"] for s in body["stops"]] == ["Barcelona", "Girona", "Sitges"]

    # Removing one keeps the other, and an edit on the old version is refused.
    stale = team.as_("ann").put(f"/trips/{team.id}/places?expectedVersion={version}", json={"places": []})
    assert stale.status_code == 409
    res = team.as_("ann").put(f"/trips/{team.id}/places?expectedVersion={body['version']}",
                              json={"places": places[1:]})
    assert [s["name"] for s in res.json()["stops"]] == ["Barcelona", "Sitges"]

    denied = team.as_("out").put(f"/trips/{team.id}/places?expectedVersion={res.json()['version']}", json={"places": []})
    assert denied.status_code in (403, 404)


def test_a_place_listed_twice_is_refused(team):
    version = team.as_("owner").get(f"/trips/{team.id}").json()["version"]
    twice = [{"placeId": place_id_for("Barcelona"), "name": "Barcelona"}]
    res = team.as_("owner").put(f"/trips/{team.id}/places?expectedVersion={version}", json={"places": twice})
    assert res.status_code == 422
