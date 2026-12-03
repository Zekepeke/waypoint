"""Traveling mode (Sprint 3, Story 5; app/services/travel.py): a trip goes planning -> traveling -> completed. It's
started on day 1, its members finish its days one at a time, and finishing the last one completes it."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.repositories import trip_versions
from app.tests.test_trip_album import FakeDb, _client, _trip


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    """A five-day trip (June 1-5) in planning; versioned edits applied straight to it, and recorded."""
    db = FakeDb()
    _trip(db, finished=False)
    db.store["trips/t1"]["version"] = 0
    applied: list[dict[str, Any]] = []

    def mutate(_db, trip_id, expected, updated_by, apply, **kwargs):  # type: ignore[no-untyped-def]
        doc = db.store[f"trips/{trip_id}"]
        if expected is not None and expected != doc["version"]:
            from app.errors import TripConflict

            raise TripConflict(doc["version"])
        fields = apply(None, None, doc)
        applied.append({"expected": expected, "by": updated_by, "label": kwargs.get("label"), **fields})
        doc.update(fields)
        doc["version"] += 1
        return doc["version"]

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


def _start(db: FakeDb, uid: str = "owner"):  # type: ignore[no-untyped-def]
    return _client(db, uid).post(f"/trips/t1/start?expectedVersion={db.store['trips/t1']['version']}")


def _finish(db: FakeDb, day: int, uid: str = "owner", rate: bool = True):  # type: ignore[no-untyped-def]
    """Finish a day. Whoever finishes the last day rates the trip first (rate=False leaves it unrated)."""
    if rate and f"trips/t1/tripReviews/{uid}" not in db.store:
        now = datetime.now(timezone.utc)
        db.store[f"trips/t1/tripReviews/{uid}"] = {"uid": uid, "stars": 5, "text": "", "createdAt": now, "updatedAt": now}
    version = db.store["trips/t1"]["version"]
    return _client(db, uid).post(f"/trips/t1/travel/days/{day}/finish?expectedVersion={version}")


def test_a_trip_in_planning_says_so():
    trip = _trip(finished=False)
    assert (trip.status, trip.current_day, trip.completed_days) == ("planning", None, {})


def test_starting_the_trip_opens_it_on_day_one(db):
    res = _start(db)
    assert res.status_code == 200, res.text
    body = res.json()
    assert (body["status"], body["currentDay"], body["completedDays"]) == ("traveling", 1, {})
    assert body["finishedAt"] is not None
    assert db.applied[0]["expected"] == 0 and db.applied[0]["label"] == "Started the trip"  # a versioned edit


def test_an_editor_can_start_it_but_a_viewer_cant(db):
    refused = _start(db, "friend")
    assert refused.status_code == 403
    db.store["trips/t1"]["tripMembers"]["friend"]["role"] = "editor"
    assert _start(db, "friend").status_code == 200


def test_someone_not_on_the_trip_cant_start_or_finish_it(db):
    assert _start(db, "stranger").status_code in (403, 404)
    _start(db)
    assert _finish(db, 1, "stranger").status_code in (403, 404)
    assert db.store["trips/t1"]["currentDay"] == 1


def test_a_started_trip_cant_be_started_again(db):
    _start(db)
    res = _start(db)
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ALREADY_STARTED"


def test_a_stale_start_is_a_conflict(db):
    res = _client(db, "owner").post("/trips/t1/start?expectedVersion=7")
    assert res.status_code == 409
    assert db.store["trips/t1"].get("finishedAt") is None


def test_finishing_the_current_day_locks_it_and_moves_on(db):
    _start(db)
    res = _finish(db, 1, "friend")  # any member, viewers included
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "traveling" and body["currentDay"] == 2
    assert body["completedDays"]["1"]["by"] == "friend" and body["completedDays"]["1"]["at"]
    assert db.applied[-1]["label"] == "Finished day 1"


def test_only_the_current_day_can_be_finished(db):
    _start(db)
    ahead = _finish(db, 3)
    assert ahead.status_code == 409 and ahead.json()["error"]["code"] == "DAY_NOT_CURRENT"
    _finish(db, 1)
    again = _finish(db, 1)  # someone else finished it first
    assert again.status_code == 409 and again.json()["error"]["code"] == "DAY_NOT_CURRENT"
    assert db.store["trips/t1"]["currentDay"] == 2


def test_days_cant_be_finished_before_the_trip_starts(db):
    res = _finish(db, 1)
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_NOT_TRAVELING"


def test_finishing_the_last_day_completes_the_trip(db):
    _start(db)
    for day in range(1, 5):
        assert _finish(db, day).json()["status"] == "traveling"
    res = _finish(db, 5)
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "completed" and body["endedAt"] is not None
    assert sorted(body["completedDays"]) == ["1", "2", "3", "4", "5"]
    assert db.applied[-1]["label"] == "Finished the trip"


def test_whoever_finishes_the_last_day_rates_the_trip_first(db):
    _start(db)
    for day in range(1, 5):
        _finish(db, day, rate=False)  # only the last day asks for it
    res = _finish(db, 5, "friend", rate=False)
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_REVIEW_NEEDED"
    assert _client(db, "friend").put("/trips/t1/trip-review", json={"stars": 4}).status_code == 200
    assert _finish(db, 5, "friend", rate=False).json()["status"] == "completed"


def test_a_trip_being_planned_cant_be_rated_yet(db):
    res = _client(db, "owner").put("/trips/t1/trip-review", json={"stars": 4})
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_NOT_TRAVELING"


def test_the_group_sees_every_members_rating_and_the_average(db):
    _start(db)
    _client(db, "owner").put("/trips/t1/trip-review", json={"stars": 5, "text": "Best trip"})
    _client(db, "friend").put("/trips/t1/trip-review", json={"stars": 4})
    body = _client(db, "friend").get("/trips/t1/trip-review").json()
    assert (body["average"], body["count"]) == (4.5, 2)
    assert body["mine"]["uid"] == "friend" and body["mine"]["stars"] == 4
    assert {r["uid"] for r in body["reviews"]} == {"owner", "friend"}
    assert _client(db, "stranger").get("/trips/t1/trip-review").status_code in (403, 404)


@pytest.mark.parametrize("stars", [0, 6, 4.5, None])
def test_a_trip_rating_is_whole_stars_from_one_to_five(db, stars):
    _start(db)
    assert _client(db, "owner").put("/trips/t1/trip-review", json={"stars": stars}).status_code == 422


def test_a_completed_trip_takes_no_more_days(db):
    _start(db)
    for day in range(1, 6):
        _finish(db, day)
    res = _finish(db, 5)
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ENDED"


def test_back_to_planning_starts_its_days_over(db):
    _start(db)
    _finish(db, 1)
    version = db.store["trips/t1"]["version"]
    res = _client(db, "owner").put(f"/trips/t1/finished?expectedVersion={version}", json={"finished": False})
    assert res.status_code == 200
    body = res.json()
    assert (body["status"], body["currentDay"], body["completedDays"]) == ("planning", None, {})
    assert _start(db).json()["currentDay"] == 1


def test_finishing_the_planning_the_old_way_starts_the_trip(db):
    res = _client(db, "owner").put("/trips/t1/finished?expectedVersion=0", json={"finished": True})
    assert res.status_code == 200
    assert (res.json()["status"], res.json()["currentDay"]) == ("traveling", 1)


def test_a_trip_started_before_traveling_mode_is_on_day_one():
    trip = _trip(finished=True)  # finishedAt only, as trips finished before Story 5 are stored
    assert (trip.status, trip.current_day) == ("traveling", 1)


def test_a_copy_starts_in_planning():
    from app.services import trip_copies

    assert {"currentDay", "completedDays", "finishedAt", "endedAt"} <= set(trip_copies._LEFT_BEHIND)
