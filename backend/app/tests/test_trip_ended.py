"""Ending a trip for good (POST /trips/{tripId}/end): the owner only, once it's finished, and from then on nothing
on it can be changed (app/services/trip_ended.py), whichever route is asked."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.repositories import trip_versions
from app.services.trip_ended import ended_trip_id
from app.tests.test_trip_album import FakeDb, _client, _trip


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    db = FakeDb()
    _trip(db, finished=True)
    applied: list[dict[str, Any]] = []

    def mutate(_db, trip_id, expected, updated_by, apply):  # type: ignore[no-untyped-def]
        fields = apply(None, None, db.store[f"trips/{trip_id}"])
        applied.append({"expected": expected, "by": updated_by, **fields})
        db.store[f"trips/{trip_id}"].update(fields)
        return expected + 1

    monkeypatch.setattr(trip_versions, "mutate_trip", mutate)
    db.applied = applied  # type: ignore[attr-defined]
    return db


@pytest.fixture(autouse=True)
def _clear_overrides():
    from app.dependencies import get_db, optional_profile, require_profile
    from app.main import app

    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def _ended(db: FakeDb) -> None:
    db.store["trips/t1"].update({"endedAt": datetime(2026, 6, 6, tzinfo=timezone.utc), "endedBy": "owner"})


def _rated(db: FakeDb, uid: str = "owner", stars: int = 5) -> None:
    now = datetime(2026, 6, 5, tzinfo=timezone.utc)
    db.store[f"trips/t1/tripReviews/{uid}"] = {"uid": uid, "stars": stars, "text": "", "createdAt": now, "updatedAt": now}


def test_the_owner_ends_a_finished_trip(db):
    _rated(db)
    res = _client(db, "owner").post("/trips/t1/end?expectedVersion=4")
    assert res.status_code == 200, res.text
    assert res.json()["endedAt"] is not None and res.json()["endedBy"] == "owner"
    assert db.applied[0]["expected"] == 4  # a versioned edit


def test_the_owner_rates_the_trip_before_ending_it(db):
    res = _client(db, "owner").post("/trips/t1/end?expectedVersion=0")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_REVIEW_NEEDED"
    assert db.store["trips/t1"].get("endedAt") is None
    rated = _client(db, "owner").put("/trips/t1/trip-review", json={"stars": 4, "text": "  So good  "})
    assert rated.status_code == 200, rated.text
    assert rated.json()["mine"]["stars"] == 4 and rated.json()["mine"]["text"] == "So good"
    assert _client(db, "owner").post("/trips/t1/end?expectedVersion=0").status_code == 200


@pytest.mark.parametrize("signed_header", [True, False])
def test_once_ended_its_ratings_and_reviews_are_final_too(db, signed_header):
    # Every member's Wrapped is made from the same trip, whoever ended it and whenever they open theirs. Refused
    # before the route (the app's requests) and by the services themselves.
    _rated(db, "friend", 4)
    _ended(db)
    friend = _client(db, "friend")
    if signed_header:
        friend.headers["Authorization"] = "Bearer signed-in"
    for res in (
        friend.put("/trips/t1/trip-review", json={"stars": 1}),
        friend.put("/trips/t1/reviews/p1", json={"stars": 1}),
        friend.delete("/trips/t1/reviews/p1"),
    ):
        assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ENDED", res.text
    assert db.store["trips/t1/tripReviews/friend"]["stars"] == 4
    assert friend.get("/trips/t1/trip-review").json()["mine"]["stars"] == 4  # still read


@pytest.mark.parametrize("role", ["editor", "viewer"])
def test_any_member_ends_it_for_everyone(db, role):
    db.store["trips/t1"]["tripMembers"]["friend"]["role"] = role
    _rated(db, "friend")
    res = _client(db, "friend").post("/trips/t1/end?expectedVersion=0")
    assert res.status_code == 200, res.text
    assert res.json()["endedBy"] == "friend"
    assert _client(db, "owner").get("/trips/t1").json()["endedAt"] is not None  # ended for the owner too


def test_someone_not_on_the_trip_cant_end_it(db):
    _rated(db, "stranger")
    assert _client(db, "stranger").post("/trips/t1/end?expectedVersion=0").status_code in (403, 404)
    assert db.store["trips/t1"].get("endedAt") is None


def test_a_trip_still_being_planned_cant_be_ended(db):
    db.store["trips/t1"]["finishedAt"] = None
    res = _client(db, "owner").post("/trips/t1/end?expectedVersion=0")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_NOT_FINISHED"


def test_it_ends_once(db):
    _ended(db)
    res = _client(db, "owner").post("/trips/t1/end?expectedVersion=0")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ENDED"


def test_an_ended_trip_takes_no_edits_its_planning_album_or_journal(db):
    _ended(db)
    owner = _client(db, "owner")
    owner.headers["Authorization"] = "Bearer signed-in"  # as the app sends it (the test's own sign-in skips it)
    for res in (
        owner.put("/trips/t1/name?expectedVersion=0", json={"name": "New name"}),
        owner.put("/trips/t1/finished?expectedVersion=0", json={"finished": False}),  # back to planning
        owner.post("/trips/t1/journal", json={"text": "One more", "day": 1}),
        owner.delete("/trips/t1/album/p1"),
        owner.put("/trips/t1/plan/days?expectedVersion=0", json={}),
    ):
        assert res.status_code == 409, res.text
        assert res.json()["error"]["code"] == "TRIP_ENDED"
    assert db.store["trips/t1"]["name"] == "Lisbon" and db.applied == []


def test_reading_it_still_works(db):
    _ended(db)
    res = _client(db, "owner").get("/trips/t1/journal")
    assert res.status_code == 200, res.text


@pytest.mark.parametrize(("method", "path"), [
    ("DELETE", "/trips/t1"),
    ("PUT", "/trips/t1/visibility"),
    ("PUT", "/trips/t1/description"),
    ("PUT", "/trips/t1/rating"),  # someone not on it, on Browse Trips
    ("POST", "/trips/t1/copy"),
    ("DELETE", "/trips/t1/members/friend"),
    ("PUT", "/trips/t1/location"),
    ("POST", "/trips/t1/assistant/conversations"),
    ("POST", "/trips/t1/assistant/conversations/c1/messages"),
    ("GET", "/trips/t1/plan"),
])
def test_what_an_ended_trip_still_takes(method, path):
    # Deleting, sharing, rating and copying it, leaving, and talking with the assistant: none change the trip.
    assert ended_trip_id(method, path) is None


@pytest.mark.parametrize(("method", "path"), [
    ("PUT", "/trips/t1/name"),
    ("POST", "/trips/t1/generate"),
    ("PUT", "/trips/t1/dates"),
    ("POST", "/trips/t1/album"),
    ("POST", "/trips/t1/journal"),
    ("PUT", "/trips/t1/journal/final"),
    ("PUT", "/trips/t1/trip-review"),
    ("PUT", "/trips/t1/reviews/p1"),
    ("DELETE", "/trips/t1/reviews/p1"),
    ("PUT", "/trips/t1/flight-route/select"),
    ("POST", "/trips/t1/personal-plans/d1"),
    ("POST", "/trips/t1/assistant/changes/c1/apply"),
    ("POST", "/trips/t1/assistant/attachments"),
    ("POST", "/trips/t1/invites"),
])
def test_what_it_refuses(method, path):
    assert ended_trip_id(method, path) == "t1"


def test_checking_a_road_trip_route_isnt_about_a_trip():
    assert ended_trip_id("POST", "/trips/validate-route") is None


def test_every_write_to_a_trip_goes_through_the_ended_trip_check():
    # Any router under /trips/{tripId} without the check would let an ended trip change (a budget expense, a packing
    # item, a restored version...), and its members' Wraps would no longer agree.
    from fastapi.routing import APIRoute

    from app.main import app
    from app.services.trip_ended import refuse_ended_trip_edits

    unchecked = [
        f"{sorted(route.methods)} {route.path}"
        for route in app.routes
        if isinstance(route, APIRoute) and route.path.startswith("/trips/{")
        and route.methods & {"POST", "PUT", "PATCH", "DELETE"}
        and not any(dep.call is refuse_ended_trip_edits for dep in route.dependant.dependencies)
    ]
    assert unchecked == []


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/trips/t1/settlements"),
    ("DELETE", "/trips/t1/settlements/s1"),
])
def test_settling_up_goes_on_after_the_trip(method, path):
    assert ended_trip_id(method, path) is None


@pytest.mark.parametrize(("method", "path"), [
    ("POST", "/trips/t1/expenses"),
    ("PUT", "/trips/t1/rooms"),
    ("POST", "/trips/t1/packing/items"),
    ("POST", "/trips/t1/versions/v1/restore"),
])
def test_what_was_spent_and_the_rest_are_final_too(method, path):
    assert ended_trip_id(method, path) == "t1"


def test_once_ended_the_owner_cant_remove_anyone(db):
    _ended(db)
    owner = _client(db, "owner")
    owner.headers["Authorization"] = "Bearer signed-in"
    res = owner.delete("/trips/t1/members/friend")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ENDED"
    assert "friend" in db.store["trips/t1"]["tripMembers"]
