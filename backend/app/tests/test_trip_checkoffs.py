"""Checking off a traveling trip's activities (Sprint 3, Story 5): the current day's only, on the group's plan (everyone
sees it) or a member's own plan of the day (only they do), with the time; undone the same way."""

from __future__ import annotations

import pytest

from app.repositories import travel as travel_repo
from app.tests.test_trip_album import FakeDb, _client
from app.tests.test_trip_travel import _clear_overrides, _finish, _start, db  # noqa: F401  (fixtures)


def _activity(name: str, place_id: str | None = None, **extra: object) -> dict[str, object]:
    return {"placeId": place_id, "name": name, "category": "sight", "startTime": "09:00", "endTime": "10:00", **extra}


@pytest.fixture
def planned(db: FakeDb) -> FakeDb:  # noqa: F811
    """The trip's first two days planned for the group, and the friend's own plan of day 1; started, on day 1."""
    for index, (when, activities) in enumerate([
        ("2026-06-01", [_activity("Belém Tower", "p1"), _activity("Lunch on the road"),
                        _activity("Fado show", pinnedId="ev1")]),
        ("2026-06-02", [_activity("Alfama", "p2")]),
    ]):
        db.store[f"trips/t1/days/{when}"] = {"date": when, "dayIndex": index, "kind": "explore", "stopName": "Lisbon",
                                             "activities": activities}
    db.store["trips/t1/personalPlans/friend_2026-06-01"] = {
        "uid": "friend", "dayId": "2026-06-01", "activities": [_activity("Surf lesson", "p9")]}
    assert _start(db).status_code == 200
    return db


def _check(db: FakeDb, day: int, key: str, uid: str = "owner", scope: str = "group"):  # type: ignore[no-untyped-def]
    return _client(db, uid).put(f"/trips/t1/travel/checkoffs/{day}/{key}?scope={scope}")


def _uncheck(db: FakeDb, day: int, key: str, uid: str = "owner", scope: str = "group"):  # type: ignore[no-untyped-def]
    return _client(db, uid).delete(f"/trips/t1/travel/checkoffs/{day}/{key}?scope={scope}")


def test_checking_off_marks_it_done_with_the_time_and_who(planned):
    res = _check(planned, 1, "p1", "friend")
    assert res.status_code == 200, res.text
    [done] = res.json()["checkoffs"]
    assert (done["activityKey"], done["name"], done["scope"], done["day"]) == ("p1", "Belém Tower", "group", 1)
    assert done["checkedAt"] and done["checkedBy"] == "friend" and done["checkedByUsername"] == "f"


def test_the_group_sees_each_others_check_offs(planned):
    _check(planned, 1, "p1", "friend")
    state = _client(planned, "owner").get("/trips/t1/travel").json()
    assert [c["activityKey"] for c in state["checkoffs"]] == ["p1"]
    assert (state["status"], state["currentDay"], state["totalDays"]) == ("traveling", 1, 5)


def test_activities_without_a_place_are_keyed_as_the_planner_keys_them(planned):
    assert _check(planned, 1, "act-1-2").status_code == 200  # the second activity, no place id
    assert _check(planned, 1, "pin-ev1").status_code == 200  # a pinned event
    assert len(_client(planned, "owner").get("/trips/t1/travel").json()["checkoffs"]) == 2


def test_unchecking_takes_it_back(planned):
    _check(planned, 1, "p1")
    res = _uncheck(planned, 1, "p1", "friend")  # anyone on the trip, for the group's plan
    assert res.status_code == 200 and res.json()["checkoffs"] == []
    assert _uncheck(planned, 1, "p1").status_code == 200  # not an error twice


def test_checking_off_twice_keeps_the_first_time(planned):
    first = _check(planned, 1, "p1").json()["checkoffs"][0]["checkedAt"]
    again = _check(planned, 1, "p1", "friend").json()["checkoffs"][0]
    assert again["checkedAt"] == first and again["checkedBy"] == "owner"


def test_an_activity_not_on_the_day_is_refused(planned):
    res = _check(planned, 1, "p2")  # day 2's
    assert res.status_code == 404 and res.json()["error"]["code"] == "ACTIVITY_NOT_FOUND"


def test_later_days_are_not_open_yet(planned):
    res = _check(planned, 2, "p2")
    assert res.status_code == 409 and res.json()["error"]["code"] == "DAY_LOCKED"


def test_finished_days_are_locked(planned):
    _check(planned, 1, "p1")
    _finish(planned, 1)
    for res in (_check(planned, 1, "act-1-2"), _uncheck(planned, 1, "p1")):
        assert res.status_code == 409 and res.json()["error"]["code"] == "DAY_LOCKED"
    assert _check(planned, 2, "p2").status_code == 200  # the day it moved on to
    state = _client(planned, "owner").get("/trips/t1/travel").json()
    assert [c["activityKey"] for c in state["checkoffs"]] == ["p1", "p2"]  # day 1's kept


def test_nothing_is_checked_off_before_the_trip_starts(db):  # noqa: F811
    db.store["trips/t1/days/2026-06-01"] = {"date": "2026-06-01", "dayIndex": 0, "kind": "explore",
                                            "stopName": "Lisbon", "activities": [_activity("Belém Tower", "p1")]}
    res = _check(db, 1, "p1")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_NOT_TRAVELING"


def test_your_own_plan_is_checked_off_for_you_alone(planned):
    res = _check(planned, 1, "p9", "friend", scope="mine")
    assert res.status_code == 200
    assert [(c["activityKey"], c["scope"]) for c in res.json()["checkoffs"]] == [("p9", "mine")]
    assert _client(planned, "owner").get("/trips/t1/travel").json()["checkoffs"] == []  # private
    # The owner has no plan of their own that day, so nothing of theirs to check off.
    assert _check(planned, 1, "p9", "owner", scope="mine").status_code == 404
    # And a group activity isn't on the friend's own plan.
    assert _check(planned, 1, "p1", "friend", scope="mine").status_code == 404


def test_someone_not_on_the_trip_sees_and_checks_nothing(planned):
    assert _client(planned, "stranger").get("/trips/t1/travel").status_code in (403, 404)
    assert _check(planned, 1, "p1", "stranger").status_code in (403, 404)


def test_a_completed_trip_takes_no_check_offs(planned):
    for day in range(1, 6):
        _finish(planned, day)
    res = _check(planned, 5, "p1")
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_ENDED"


def test_leaving_takes_your_own_check_offs_and_reviews_but_not_the_groups(planned):
    _check(planned, 1, "p1", "friend")
    _check(planned, 1, "p9", "friend", scope="mine")
    _client(planned, "friend").put("/trips/t1/reviews/p1", json={"stars": 4, "text": "Lovely"})
    assert travel_repo.delete_for_user(planned, "t1", "friend") == 2
    keys = [p for p in planned.store if "/checkoffs/" in p or "/placeReviews/" in p]
    assert keys == ["trips/t1/checkoffs/group__1__p1"]
