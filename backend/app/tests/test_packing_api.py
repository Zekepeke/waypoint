"""The group packing list (Sprint 3, Story 4): /trips/{id}/packing.

Three layers: the merge that regenerating does (pure), the routes' access checks with the repositories stubbed, and
the whole flow on the Firestore emulator with a real generated plan (an owner, an editor and a stranger)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterator
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.repositories import trips as trips_repo
from app.repositories.packing import PackingDoc, PackingItem
from app.repositories.trip_membership import leave_trip
from app.schemas.trips import TripMember, TripOut, TripPreferencesOut
from app.schemas.users import UserOut
from app.services.packing import merge_suggestions
from app.services.packing_rules import Suggestion
from app.services.weather import WeatherService
from app.tests.test_collab_editing import Collab
from recommendation_system.schemas import DayWeather
from recommendation_system.storage import repository as plan_repo

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
T1 = datetime(2026, 1, 2, tzinfo=timezone.utc)


# ---- regenerating: the merge -------------------------------------------------------------------------------------


def _suggestion(key: str, quantity: int = 1, reason: str = "because") -> Suggestion:
    return Suggestion(rule_key=key, name=key.title(), category="Gear", quantity=quantity, reason=reason,
                      default_assignee="everyone")


def _suggested(key: str, **fields: Any) -> PackingItem:
    defaults: dict[str, Any] = dict(name=key.title(), category="Gear", quantity=1, reason="because", assignee="everyone")
    return PackingItem(id=f"s_{key}", source="suggested", created_at=T0, updated_at=T0, rule_key=key,
                       **{**defaults, **fields})


def test_the_first_run_fills_the_list_with_default_assignees() -> None:
    doc = PackingDoc()
    summary = merge_suggestions(doc, [_suggestion("umbrella"), _suggestion("car_charger")], now=T1, version=4, uid="me")
    assert set(doc.items) == {"s_umbrella", "s_car_charger"}
    assert doc.items["s_umbrella"].assignee == "everyone"
    assert doc.items["s_umbrella"].created_by == "me"
    assert (summary.added, summary.updated, summary.removed) == (2, 0, 0)
    assert doc.generated_for_version == 4 and doc.generated_at == T1


def test_regenerating_keeps_everything_members_did_and_adds_whats_new() -> None:
    custom = PackingItem(id="c_1", name="Camera", category="Misc", quantity=1, source="custom", created_at=T0,
                         updated_at=T0, touched=True)
    # A member's own item, assigned to themselves (their "You" section) and checked off.
    mine_checked = PackingItem(id="c_2", name="Board games", category="Misc", quantity=1, source="custom",
                               created_at=T0, updated_at=T0, assignee="me", packed_by={"me": T0}, touched=True)
    assigned = _suggested("sunscreen", assignee="friend", touched=True)
    checked = _suggested("socks", packed_by={"me": T0}, touched=True)
    edited = _suggested("shirts", quantity=9, touched=True)
    untouched_gone = _suggested("swimsuit")  # its rule no longer fires
    untouched_changed = _suggested("underwear")
    doc = PackingDoc(items={i.id: i for i in (custom, mine_checked, assigned, checked, edited, untouched_gone,
                                              untouched_changed)},
                     dismissed={"sun_hat"})

    summary = merge_suggestions(doc, [
        _suggestion("umbrella"),  # new: rain since
        _suggestion("sun_hat"),  # a member removed it: stays gone
        _suggestion("socks", quantity=5),
        _suggestion("shirts", quantity=3),
        _suggestion("underwear", quantity=5, reason="5 days"),
    ], now=T1, version=7, uid="me")

    assert set(doc.items) == {"c_1", "c_2", "s_sunscreen", "s_socks", "s_shirts", "s_underwear", "s_umbrella"}
    kept = doc.items["c_2"]
    assert (kept.name, kept.assignee, kept.packed_by) == ("Board games", "me", {"me": T0})
    assert doc.items["s_sunscreen"].assignee == "friend"  # kept, though no longer suggested
    assert doc.items["s_socks"].packed_by == {"me": T0} and doc.items["s_socks"].quantity == 1
    assert doc.items["s_shirts"].quantity == 9
    assert doc.items["s_underwear"].quantity == 5 and doc.items["s_underwear"].reason == "5 days"
    assert (summary.added, summary.updated, summary.removed) == (1, 1, 1)


# ---- access, with the repositories stubbed -----------------------------------------------------------------------


def _profile(uid: str) -> UserOut:
    return UserOut(uid=uid, username=uid, email=f"{uid}@example.com", auth_provider="password", photo_url=None,
                   created_at=T0)


def _trip(*members: str, visibility: str = "public") -> TripOut:
    return TripOut(id="t1", name="Trip", trip_type="destination", start_date=T0.date(), end_date=T0.date(),
                   is_round_trip=False, visibility=visibility, destination_summary="Barcelona",  # type: ignore[arg-type]
                   preferences=TripPreferencesOut(), created_at=T0, updated_at=T0,
                   trip_members={uid: TripMember(role="editor", joined_at=T0) for uid in members})


@pytest.fixture
def stubbed() -> Iterator[TestClient]:
    app.dependency_overrides[dependencies.require_profile] = lambda: _profile("uid-me")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    yield TestClient(app)
    app.dependency_overrides.clear()


ROUTES = [
    ("get", "/trips/t1/packing", None),
    ("post", "/trips/t1/packing/generate", None),
    ("post", "/trips/t1/packing/items", {"name": "Snacks"}),
    ("patch", "/trips/t1/packing/items/s_umbrella", {"quantity": 2}),
    ("delete", "/trips/t1/packing/items/s_umbrella", None),
    ("put", "/trips/t1/packing/items/s_umbrella/packed", {"packed": True}),
    ("post", "/trips/t1/packing/sections", {"name": "Camera gear"}),
    ("post", "/trips/t1/packing/items/remove", {"itemIds": ["s_umbrella"]}),
    ("delete", "/trips/t1/packing/sections/everyone", None),
]


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_a_non_member_gets_403_even_on_a_public_trip(stubbed, monkeypatch, method, path, body) -> None:
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip("someone-else"))
    res = stubbed.request(method, path, json=body)
    assert res.status_code == 403, res.text
    assert res.json()["error"]["code"] == "not_a_member"


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_a_missing_trip_is_404(stubbed, monkeypatch, method, path, body) -> None:
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: None)
    assert stubbed.request(method, path, json=body).status_code == 404


@pytest.mark.parametrize("method,path,body", ROUTES)
def test_signing_in_is_required(method, path, body) -> None:
    assert TestClient(app).request(method, path, json=body).status_code == 401


@pytest.mark.parametrize("body", [{"name": "  "}, {"name": "x" * 81}, {"name": "Tent", "quantity": 0},
                                  {"name": "Tent", "quantity": 100}, {"name": "Tent", "category": "Food"}])
def test_bad_items_are_422(stubbed, monkeypatch, body) -> None:
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip("uid-me"))
    assert stubbed.post("/trips/t1/packing/items", json=body).status_code == 422


@pytest.mark.parametrize("body", [{"itemIds": []}, {"itemIds": ["bad id!"]}, {}])
def test_bad_bulk_removals_are_422(stubbed, monkeypatch, body) -> None:
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip("uid-me"))
    assert stubbed.post("/trips/t1/packing/items/remove", json=body).status_code == 422


@pytest.mark.parametrize("body", [{"name": "  "}, {"name": "x" * 41}, {}])
def test_bad_sections_are_422(stubbed, monkeypatch, body) -> None:
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip("uid-me"))
    assert stubbed.post("/trips/t1/packing/sections", json=body).status_code == 422


# ---- end to end, on the emulator ---------------------------------------------------------------------------------


class Packing:
    def __init__(self, collab: Collab) -> None:
        self.c = collab
        self.url = f"/trips/{collab.trip_id}/packing"

    def as_(self, uid: str) -> TestClient:
        client = self.c.as_(uid)
        app.dependency_overrides[dependencies.get_weather_service] = lambda: WeatherService(enabled=False)
        return client

    def generate(self, uid: str) -> dict[str, Any]:
        res = self.as_(uid).post(f"{self.url}/generate")
        assert res.status_code == 200, res.text
        return res.json()

    def get(self, uid: str) -> dict[str, Any]:
        res = self.as_(uid).get(self.url)
        assert res.status_code == 200, res.text
        return res.json()

    @staticmethod
    def item(listing: dict[str, Any], item_id: str) -> dict[str, Any]:
        return next(i for i in listing["items"] if i["id"] == item_id)

    def make_it_rain(self) -> None:
        days = plan_repo.load_days(self.c.db, self.c.trip_id)
        days[0].weather = DayWeather(max_temperature=60, min_temperature=50, precipitation_likelihood=90,
                                     condition="Rain")
        plan_repo.save_day_weather(self.c.db, self.c.trip_id, days)


@pytest.fixture
def packing(emulator_db, api, unique_uid) -> Packing:
    return Packing(Collab(emulator_db, api, unique_uid[-8:]))


def test_generating_fills_the_list_grouped_by_category(packing) -> None:
    assert packing.get(packing.c.owner)["items"] == []
    listing = packing.generate(packing.c.editor)
    names = {i["id"] for i in listing["items"]}
    assert {"s_toothbrush", "s_walking_shoes", "s_phone_charger"} <= names
    assert listing["generation"]["added"] == len(listing["items"])
    assert listing["generatedForVersion"] == listing["tripVersion"] and listing["stale"] is False
    assert listing["updatedAt"] is not None
    # it's stored: the owner sees the same list
    assert [i["id"] for i in packing.get(packing.c.owner)["items"]] == [i["id"] for i in listing["items"]]


def test_custom_items_and_removals_persist(packing) -> None:
    packing.generate(packing.c.owner)
    added = packing.as_(packing.c.editor).post(f"{packing.url}/items", json={
        "name": "  Board   games ", "category": "Misc", "quantity": 2, "assignee": packing.c.editor})
    assert added.status_code == 201, added.text
    custom = next(i for i in added.json()["items"] if i["source"] == "custom")
    assert (custom["name"], custom["quantity"], custom["assignee"]) == ("Board games", 2, packing.c.editor)

    before = added.json()["updatedAt"]
    assert packing.as_(packing.c.owner).delete(f"{packing.url}/items/s_toothbrush").status_code == 200
    listing = packing.get(packing.c.owner)
    # every change moves it, removals included
    assert datetime.fromisoformat(listing["updatedAt"]) > datetime.fromisoformat(before)
    ids = {i["id"] for i in listing["items"]}
    assert custom["id"] in ids and "s_toothbrush" not in ids
    assert packing.as_(packing.c.owner).delete(f"{packing.url}/items/s_toothbrush").status_code == 404

    # a removed suggestion isn't suggested again
    assert "s_toothbrush" not in {i["id"] for i in packing.generate(packing.c.owner)["items"]}


def test_assigning_to_a_member_everyone_or_nobody(packing) -> None:
    packing.generate(packing.c.owner)
    client = packing.as_(packing.c.owner)
    res = client.patch(f"{packing.url}/items/s_first_aid", json={"assignee": packing.c.editor})
    assert packing.item(res.json(), "s_first_aid")["assignee"] == packing.c.editor
    res = client.patch(f"{packing.url}/items/s_first_aid", json={"assignee": None})
    assert packing.item(res.json(), "s_first_aid")["assignee"] is None

    bad = client.patch(f"{packing.url}/items/s_first_aid", json={"assignee": packing.c.stranger})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_ASSIGNEE"
    assert client.patch(f"{packing.url}/items/nope", json={"quantity": 2}).status_code == 404


def test_check_offs_are_per_member_on_everyone_items_and_shared_on_others(packing) -> None:
    packing.generate(packing.c.owner)
    owner, editor = packing.c.owner, packing.c.editor

    # "everyone" items: each member checks their own copy
    packing.as_(owner).put(f"{packing.url}/items/s_toothbrush/packed", json={"packed": True})
    listing = packing.get(editor)
    assert set(packing.item(listing, "s_toothbrush")["packedBy"]) == {owner}
    packing.as_(editor).put(f"{packing.url}/items/s_toothbrush/packed", json={"packed": True})
    packing.as_(owner).put(f"{packing.url}/items/s_toothbrush/packed", json={"packed": False})
    assert set(packing.item(packing.get(owner), "s_toothbrush")["packedBy"]) == {editor}

    # anything else is packed once, by whoever; unchecking it clears it
    packing.as_(editor).put(f"{packing.url}/items/s_first_aid/packed", json={"packed": True})
    assert set(packing.item(packing.get(owner), "s_first_aid")["packedBy"]) == {editor}
    packing.as_(owner).put(f"{packing.url}/items/s_first_aid/packed", json={"packed": False})
    assert packing.item(packing.get(owner), "s_first_aid")["packedBy"] == {}


def test_regenerating_after_the_itinerary_changes_keeps_members_work(packing) -> None:
    owner, editor = packing.c.owner, packing.c.editor
    packing.generate(owner)
    assert "s_umbrella" not in {i["id"] for i in packing.get(owner)["items"]}
    client = packing.as_(editor)
    # The editor's own item, in their own section, checked off.
    custom = client.post(f"{packing.url}/items", json={"name": "Board games", "assignee": editor}).json()
    custom_id = next(i["id"] for i in custom["items"] if i["source"] == "custom")
    client.put(f"{packing.url}/items/{custom_id}/packed", json={"packed": True})
    client.patch(f"{packing.url}/items/s_first_aid", json={"assignee": owner})
    client.put(f"{packing.url}/items/s_socks/packed", json={"packed": True})

    packing.make_it_rain()
    listing = packing.generate(owner)

    assert "s_umbrella" in {i["id"] for i in listing["items"]}
    assert listing["generation"]["added"] >= 1
    kept = packing.item(listing, custom_id)
    assert (kept["name"], kept["assignee"], set(kept["packedBy"])) == ("Board games", editor, {editor})
    assert packing.item(listing, "s_first_aid")["assignee"] == owner
    assert set(packing.item(listing, "s_socks")["packedBy"]) == {editor}


def test_a_member_who_leaves_drops_out_of_assignments_and_check_offs(packing) -> None:
    owner, editor = packing.c.owner, packing.c.editor
    packing.generate(owner)
    client = packing.as_(editor)
    client.patch(f"{packing.url}/items/s_first_aid", json={"assignee": editor})
    client.put(f"{packing.url}/items/s_toothbrush/packed", json={"packed": True})

    leave_trip(packing.c.db, packing.c.trip_id, editor)

    listing = packing.get(owner)
    assert packing.item(listing, "s_first_aid")["assignee"] is None
    assert packing.item(listing, "s_toothbrush")["packedBy"] == {}
    # and they can't change it anymore
    gone = packing.as_(editor).put(f"{packing.url}/items/s_first_aid/packed", json={"packed": True})
    assert gone.status_code == 403


def test_the_stranger_gets_403(packing) -> None:
    packing.generate(packing.c.owner)
    res = packing.as_(packing.c.stranger).get(packing.url)
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"


def test_generating_without_an_itinerary_is_409(packing) -> None:
    for snap in packing.c.db.collection("trips").document(packing.c.trip_id).collection("days").stream():
        snap.reference.delete()
    res = packing.as_(packing.c.owner).post(f"{packing.url}/generate")
    assert res.status_code == 409 and res.json()["error"]["code"] == "NO_ITINERARY"


def test_members_make_sections_put_items_in_them_and_delete_them(packing) -> None:
    owner, editor = packing.c.owner, packing.c.editor
    packing.generate(owner)
    made = packing.as_(editor).post(f"{packing.url}/sections", json={"name": "  Camera   gear "})
    assert made.status_code == 201, made.text
    section = made.json()["sections"][0]
    assert (section["name"], section["createdBy"]) == ("Camera gear", editor)
    assert section["id"].startswith("g_")

    # names are unique (ignoring case), and can't be one the page already uses
    for name in ("camera GEAR", "Everyone", "not assigned"):
        taken = packing.as_(owner).post(f"{packing.url}/sections", json={"name": name})
        assert taken.status_code == 409 and taken.json()["error"]["code"] == "PACKING_SECTION_EXISTS"

    # items go in it by its id, added there or moved there
    client = packing.as_(owner)
    added = client.post(f"{packing.url}/items", json={"name": "Tripod", "assignee": section["id"]})
    tripod = next(i for i in added.json()["items"] if i["name"] == "Tripod")
    assert tripod["assignee"] == section["id"]
    moved = client.patch(f"{packing.url}/items/s_phone_charger", json={"assignee": section["id"]})
    assert packing.item(moved.json(), "s_phone_charger")["assignee"] == section["id"]
    bad = client.patch(f"{packing.url}/items/s_phone_charger", json={"assignee": "g_nope"})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "INVALID_ASSIGNEE"

    # deleting it takes its items with it, and a removed suggestion stays removed
    gone = client.delete(f"{packing.url}/sections/{section['id']}")
    assert gone.status_code == 200, gone.text
    listing = gone.json()
    assert listing["sections"] == []
    ids = {i["id"] for i in listing["items"]}
    assert tripod["id"] not in ids and "s_phone_charger" not in ids
    assert "s_phone_charger" not in {i["id"] for i in packing.generate(owner)["items"]}
    assert client.delete(f"{packing.url}/sections/{section['id']}").status_code == 404


def test_deleting_everyone_or_not_assigned_clears_just_those_items(packing) -> None:
    owner = packing.c.owner
    listing = packing.generate(owner)
    everyone = {i["id"] for i in listing["items"] if i["assignee"] == "everyone"}
    unassigned = {i["id"] for i in listing["items"] if i["assignee"] is None}
    assert everyone and unassigned
    client = packing.as_(owner)

    after = client.delete(f"{packing.url}/sections/unassigned").json()
    assert {i["id"] for i in after["items"]} == everyone
    after = client.delete(f"{packing.url}/sections/everyone").json()
    assert after["items"] == []
    # a member's own section isn't one you can delete
    assert client.delete(f"{packing.url}/sections/{owner}").status_code == 404


def test_removing_a_whole_category_of_a_section_at_once(packing) -> None:
    owner = packing.c.owner
    listing = packing.generate(owner)
    clothing = [i["id"] for i in listing["items"] if i["category"] == "Clothing" and i["assignee"] == "everyone"]
    assert clothing
    res = packing.as_(owner).post(f"{packing.url}/items/remove", json={"itemIds": [*clothing, "s_already_gone"]})
    assert res.status_code == 200, res.text
    left = res.json()["items"]
    assert not any(i["id"] in clothing for i in left)
    assert any(i["category"] != "Clothing" for i in left)
    # removed suggestions stay removed
    assert not set(clothing) & {i["id"] for i in packing.generate(owner)["items"]}
