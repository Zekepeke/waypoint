"""The group budget through the API (Sprint 3, Story 6), one test per acceptance criterion and the rules around
them: who can add, change and undo what, and that only the trip's members see any of it."""

from __future__ import annotations

from typing import Any

import pytest

from app.main import app
from app.dependencies import verify_token
from app.tests.test_trip_album import T0, FakeDb, _client
from app.tests.test_trip_costs import _priced_plan
from app.tests.test_trip_travel import _clear_overrides, db  # noqa: F401  (fixtures)

PEOPLE = ["owner", "ana", "ben", "cy"]


@pytest.fixture
def group(db: FakeDb) -> FakeDb:  # noqa: F811
    """A four-person trip (the owner, Ana, Ben and Cy); Ana has Venmo and PayPal saved, Ben neither."""
    doc = db.store["trips/t1"]
    doc["tripMembers"] = {uid: {"userId": uid, "username": uid, "role": "owner" if uid == "owner" else "editor",
                                "joinedAt": T0} for uid in PEOPLE}
    doc["tripMembers"]["cy"]["role"] = "viewer"
    doc["memberIds"] = list(PEOPLE)
    doc["name"] = "Lisbon"
    for uid in PEOPLE:
        db.store[f"users/{uid}"] = {"username": uid, "email": f"{uid}@x.com", "authProvider": "password",
                                   "createdAt": T0}
    db.store["users/ana"]["paymentHandles"] = {"venmo": "ana-v", "paypal": "anapp"}
    return db


def _add(db: FakeDb, uid: str, **body: Any):  # type: ignore[no-untyped-def]
    return _client(db, uid).post("/trips/t1/expenses", json={"title": "Dinner", "category": "food", **body})


def _budget(db: FakeDb, uid: str) -> dict[str, Any]:
    res = _client(db, uid).get("/trips/t1/budget")
    assert res.status_code == 200, res.text
    return res.json()


def _net(budget: dict[str, Any]) -> dict[str, int]:
    return {b["userId"]: b["netCents"] for b in budget["balances"]}


# AC1: the group's estimated total and my share, hotels split by room.
def test_a_member_sees_the_groups_total_and_their_share_with_rooms_split(group):
    _priced_plan(group)
    budget = _budget(group, "cy")
    est = budget["estimate"]
    assert est["travelers"] == 4 and [r["memberIds"] for r in est["rooms"]] == [["owner", "ana"], ["ben", "cy"]]
    lodging = next(l for l in est["lines"] if l["key"] == "lodging")
    assert lodging["groupUsd"] == 800  # $100 a night, 4 nights, 2 rooms
    mine = next(m for m in est["members"] if m["userId"] == "cy")
    assert mine["lodgingUsd"] == 200 and mine["shareUsd"] > mine["lodgingUsd"]


# AC2: a $120 dinner split among only the members who were there.
def test_an_expense_for_some_of_the_group_leaves_the_others_balances_alone(group):
    res = _add(group, "ana", amountCents=12_000, paidBy="ana", splitMode="equal", participants=["ana", "ben"])
    assert res.status_code == 201, res.text
    assert res.json()["shares"] == {"ana": 6000, "ben": 6000} and res.json()["canEdit"]
    net = _net(_budget(group, "owner"))
    assert net == {"owner": 0, "ana": 6000, "ben": -6000, "cy": 0}


# AC3: custom amounts or percentages, which must add up.
def test_custom_amounts_are_owed_exactly_and_must_add_up(group):
    bad = _add(group, "ana", amountCents=12_000, paidBy="ana", splitMode="amounts",
               amounts={"ana": 5000, "ben": 5000})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "SPLIT_MISMATCH"
    ok = _add(group, "ana", amountCents=12_000, paidBy="ana", splitMode="amounts", amounts={"ana": 7000, "ben": 5000})
    assert ok.status_code == 201 and ok.json()["shares"] == {"ana": 7000, "ben": 5000}
    assert _net(_budget(group, "ben"))["ben"] == -5000


def test_percentages_must_add_up_to_100(group):
    bad = _add(group, "ben", amountCents=9000, paidBy="ben", splitMode="percent", percents={"ben": 50, "cy": 40})
    assert bad.status_code == 422 and bad.json()["error"]["code"] == "SPLIT_MISMATCH"
    ok = _add(group, "ben", amountCents=9000, paidBy="ben", splitMode="percent", percents={"ben": 50, "cy": 50})
    assert ok.json()["shares"] == {"ben": 4500, "cy": 4500} and ok.json()["percents"] == {"ben": 50, "cy": 50}


# AC4: an itemized receipt, each person paying their items plus tax and tip in proportion.
def test_a_receipt_split_charges_items_plus_a_proportional_share_of_tax_and_tip(group):
    res = _add(group, "owner", amountCents=4680, paidBy="owner", splitMode="items", taxCents=360, tipCents=720,
               merchant="Taberna", items=[{"name": "Pasta", "priceCents": 2000, "memberIds": ["ana"]},
                                          {"name": "Salad", "priceCents": 1000, "memberIds": ["ben"]},
                                          {"name": "Bread", "priceCents": 600, "memberIds": ["ana", "ben"]}])
    assert res.status_code == 201, res.text
    assert res.json()["shares"] == {"ana": 2990, "ben": 1690} and sum(res.json()["shares"].values()) == 4680
    assert [i["name"] for i in res.json()["items"]] == ["Pasta", "Salad", "Bread"]


# AC5: paying someone back through Venmo or PayPal, and marking it paid.
def test_paying_back_has_links_for_saved_handles_and_marking_it_paid_clears_it(group):
    _add(group, "ana", amountCents=12_000, paidBy="ana", splitMode="equal", participants=["ana", "ben"])
    [payment] = _budget(group, "ben")["payments"]
    assert (payment["fromUid"], payment["toUid"], payment["amountCents"]) == ("ben", "ana", 6000)
    assert payment["links"]["venmo"].startswith("https://venmo.com/ana-v?txn=pay&amount=60.00&note=Lisbon")
    assert payment["links"]["paypal"] == "https://paypal.me/anapp/60.00USD"
    paid = _client(group, "ben").post("/trips/t1/settlements",
                                      json={"fromUid": "ben", "toUid": "ana", "amountCents": 6000, "method": "venmo"})
    assert paid.status_code == 201, paid.text
    after = _budget(group, "ana")
    assert after["payments"] == [] and _net(after) == {"owner": 0, "ana": 0, "ben": 0, "cy": 0}
    undo = _client(group, "ana").delete(f"/trips/t1/settlements/{paid.json()['id']}")
    assert undo.status_code == 204, undo.text
    assert _net(_budget(group, "ana"))["ben"] == -6000


def test_no_handles_means_no_pay_links(group):
    _add(group, "ben", amountCents=1000, paidBy="ben", splitMode="equal", participants=["ana", "ben"])
    [payment] = _budget(group, "ana")["payments"]
    assert payment["links"]["venmo"] is None and payment["links"]["paypal"] is None


def test_handles_are_only_shown_to_the_trips_members(group):
    members = {m["userId"]: m for m in _budget(group, "ben")["members"]}
    assert (members["ana"]["venmo"], members["ana"]["paypal"]) == ("ana-v", "anapp")
    assert _client(group, "stranger").get("/trips/t1/budget").status_code in (403, 404)


# --- Who can do what ---

def test_only_whoever_added_or_paid_or_the_owner_can_change_an_expense(group):
    created = _add(group, "ana", amountCents=3000, paidBy="ben", splitMode="equal", participants=["ana", "ben"]).json()
    body = {"title": "Lunch", "amountCents": 4000, "paidBy": "ben", "splitMode": "equal", "participants": ["ana", "ben"]}
    assert _client(group, "cy").put(f"/trips/t1/expenses/{created['id']}", json=body).status_code == 403
    for uid in ("ana", "ben", "owner"):
        res = _client(group, uid).put(f"/trips/t1/expenses/{created['id']}", json=body)
        assert res.status_code == 200 and res.json()["amountCents"] == 4000
    seen = {e["id"]: e for e in _budget(group, "cy")["expenses"]}
    assert not seen[created["id"]]["canEdit"]
    assert _client(group, "cy").delete(f"/trips/t1/expenses/{created['id']}").status_code == 403
    assert _client(group, "ben").delete(f"/trips/t1/expenses/{created['id']}").status_code == 204
    assert _budget(group, "ben")["expenses"] == []


def test_a_viewer_member_can_add_expenses_too(group):
    assert _add(group, "cy", amountCents=500, paidBy="cy", participants=["cy", "owner"]).status_code == 201


def test_only_people_on_the_trip_can_be_in_an_expense(group):
    res = _add(group, "ana", amountCents=1000, paidBy="stranger", participants=["ana"])
    assert res.status_code == 422 and res.json()["error"]["code"] == "INVALID_EXPENSE"
    res = _add(group, "ana", amountCents=1000, paidBy="ana", participants=["ana", "stranger"])
    assert res.status_code == 422


def test_an_expense_logged_from_a_stop_keeps_its_place_and_day(group):
    res = _add(group, "ana", amountCents=8000, paidBy="ana", participants=PEOPLE, day=2,
               location={"name": "Time Out Market", "placeId": "p_market", "lat": 38.7, "lng": -9.1})
    assert res.status_code == 201
    [expense] = _budget(group, "ben")["expenses"]
    assert expense["day"] == 2 and expense["location"]["placeId"] == "p_market"
    assert _add(group, "ana", amountCents=100, paidBy="ana", participants=["ana"], day=9).status_code == 422


def test_marking_a_payment_takes_one_of_the_two_people_or_the_owner(group):
    body = {"fromUid": "ben", "toUid": "ana", "amountCents": 500}
    assert _client(group, "cy").post("/trips/t1/settlements", json=body).status_code == 403
    assert _client(group, "owner").post("/trips/t1/settlements", json=body).status_code == 201
    same = {"fromUid": "ben", "toUid": "ben", "amountCents": 500}
    assert _client(group, "ben").post("/trips/t1/settlements", json=same).status_code == 422


def test_someone_who_left_keeps_their_balance_and_name(group):
    _add(group, "ben", amountCents=6000, paidBy="ben", participants=["ana", "ben", "cy"])
    del group.store["trips/t1"]["tripMembers"]["ben"]
    group.store["trips/t1"]["memberIds"].remove("ben")
    budget = _budget(group, "ana")
    former = next(b for b in budget["balances"] if b["userId"] == "ben")
    assert former["formerMember"] and former["username"] == "ben" and former["netCents"] == 4000
    assert {(p["fromUid"], p["toUid"]) for p in budget["payments"]} == {("ana", "ben"), ("cy", "ben")}


def test_every_change_tells_open_budget_pages(group):
    _add(group, "ana", amountCents=100, paidBy="ana", participants=["ana"])
    first = group.store["trips/t1/live/budget"]["version"]
    _add(group, "ana", amountCents=100, paidBy="ana", participants=["ana"])
    assert group.store["trips/t1/live/budget"]["version"] != first


def test_signed_out_visitors_get_nothing(group):
    from fastapi.testclient import TestClient

    app.dependency_overrides.pop(verify_token, None)
    from app.dependencies import get_db

    app.dependency_overrides[get_db] = lambda: group
    assert TestClient(app).get("/trips/t1/budget").status_code == 401


def test_a_receipt_with_a_discount_takes_it_off_whoever_had_it(group):
    res = _add(group, "ana", amountCents=2600, paidBy="ana", splitMode="items", taxCents=0, tipCents=0,
               items=[{"name": "Pasta", "priceCents": 2000, "memberIds": ["ana"]},
                      {"name": "Salad", "priceCents": 1000, "memberIds": ["ben"]},
                      {"name": "Happy hour", "priceCents": -400, "memberIds": ["ana"]}])
    assert res.status_code == 201, res.text
    assert res.json()["shares"] == {"ana": 1600, "ben": 1000}
