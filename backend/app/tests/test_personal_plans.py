"""Story 14 end to end on the Firestore emulator: a member's private plan for a trip day.

Runs the real routes (the `api` fixture) on a trip with a generated plan, an owner (A), an editor (B) and a stranger.
"""

from __future__ import annotations

import pytest

from app.repositories import personal_plans as repo
from app.services import account_deletion
from app.tests.test_collab_editing import Collab


@pytest.fixture
def collab(emulator_db, api, unique_uid) -> Collab:
    return Collab(emulator_db, api, unique_uid[-8:])


def url(c: Collab, day: str | None = None) -> str:
    return f"/trips/{c.trip_id}/personal-plans" + (f"/{day}" if day else "")


def first_day(c: Collab) -> str:
    return c.days()[0]["date"]


def my_plan(c: Collab, uid: str, day: str):
    return next((p for p in c.as_(uid).get(url(c)).json()["plans"] if p["dayId"] == day), None)


def visits(plan: dict) -> list[tuple]:
    return [(a["placeId"], a["name"], a["startTime"], a["endTime"]) for a in plan["activities"]]


def group_visits(c: Collab, day: str) -> list[tuple]:
    return [(a["placeId"], a["name"], a["startTime"], a["endTime"]) for a in next(d for d in c.days() if d["date"] == day)["activities"]]


def trip_doc(c: Collab) -> dict:
    return c.db.collection("trips").document(c.trip_id).get().to_dict()


def live_state(c: Collab) -> dict:
    return c.db.collection("trips").document(c.trip_id).collection("live").document("state").get().to_dict()


def stored_days(c: Collab) -> dict:
    return {s.id: s.to_dict() for s in c.db.collection("trips").document(c.trip_id).collection("days").stream()}


def plan_docs(c: Collab) -> list[str]:
    return [s.id for s in c.db.collection("trips").document(c.trip_id).collection("personalPlans").stream()]


def test_a_new_plan_starts_as_a_copy_of_the_group_day(collab):
    day = first_day(collab)
    res = collab.as_(collab.owner).post(url(collab, day))
    assert res.status_code == 201, res.text
    plan = res.json()
    assert plan["dayId"] == day and plan["stopChanged"] is False
    assert visits(plan) == group_visits(collab, day) and plan["activities"]
    assert plan["stopName"] == plan["groupStopName"]
    assert visits(my_plan(collab, collab.owner, day)) == group_visits(collab, day)


def test_create_update_and_delete_leave_the_group_trip_untouched(collab):
    day = first_day(collab)
    before = (stored_days(collab), trip_doc(collab), live_state(collab), collab.version)

    assert collab.as_(collab.editor).post(url(collab, day)).status_code == 201
    mine = my_plan(collab, collab.editor, day)
    edit = [{k: a[k] for k in ("placeId", "name", "isMeal", "startTime", "endTime")} for a in mine["activities"]]
    edit.append(collab.suggestion())  # a place from the trip's pool, at the end of the day
    res = collab.as_(collab.editor).put(url(collab, day), json={"activities": edit[1:]})  # and the first one dropped
    assert res.status_code == 200, res.text
    assert collab.suggestion()["placeId"] in [a[0] for a in visits(res.json())]
    assert edit[0]["placeId"] not in [a[0] for a in visits(res.json())]
    assert collab.as_(collab.editor).delete(url(collab, day)).status_code == 204

    after = (stored_days(collab), trip_doc(collab), live_state(collab), collab.version)
    assert after == before  # days, the whole trip doc (excludedLocations, mustVisit, version...) and live/state
    assert "mustVisit" not in before[1] or after[1]["mustVisit"] == before[1]["mustVisit"]
    assert collab.version == collab.live_version


def test_a_place_added_to_my_plan_is_mine_and_the_copied_visits_keep_the_planners(collab):
    day = first_day(collab)
    assert collab.as_(collab.editor).post(url(collab, day)).status_code == 201
    mine = my_plan(collab, collab.editor, day)
    assert {a["source"] for a in mine["activities"]} == {"planner"}  # a copy of the group day
    edit = [{k: a[k] for k in ("placeId", "name", "isMeal", "startTime", "endTime")} for a in mine["activities"]]
    added = collab.suggestion()
    res = collab.as_(collab.editor).put(url(collab, day), json={"activities": [*edit, added]})
    assert res.status_code == 200, res.text
    sources = {a["placeId"] or a["name"]: a["source"] for a in res.json()["activities"]}
    assert sources.pop(added["placeId"]) == "user"
    assert set(sources.values()) == {"planner"}


def test_member_b_cant_read_or_change_member_as_plan(collab):
    day = first_day(collab)
    assert collab.as_(collab.owner).post(url(collab, day)).status_code == 201
    a_before = my_plan(collab, collab.owner, day)

    assert my_plan(collab, collab.editor, day) is None  # B sees no plan at all, not A's
    # B has no plan: an update names no one else's, it is just "you have none", and A's is untouched
    res = collab.as_(collab.editor).put(url(collab, day), json={"activities": []})
    assert res.status_code == 404 and res.json()["error"]["code"] == "PERSONAL_PLAN_NOT_FOUND"
    assert collab.as_(collab.editor).delete(url(collab, day)).status_code == 204  # deletes B's (none), not A's
    # B making and emptying their own plan doesn't touch A's either
    assert collab.as_(collab.editor).post(url(collab, day)).status_code == 201
    assert collab.as_(collab.editor).put(url(collab, day), json={"activities": []}).status_code == 200

    assert my_plan(collab, collab.owner, day) == a_before
    assert sorted(plan_docs(collab)) == sorted([f"{collab.owner}_{day}", f"{collab.editor}_{day}"])


@pytest.mark.parametrize("method,suffix,body", [
    ("get", "", None), ("post", "/{day}", None), ("put", "/{day}", {"activities": []}), ("delete", "/{day}", None),
])
def test_a_non_member_gets_403_not_a_member(collab, method, suffix, body):
    day = first_day(collab)
    res = getattr(collab.as_(collab.stranger), method)(url(collab) + suffix.format(day=day),
                                                       **({"json": body} if body is not None else {}))
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"
    assert plan_docs(collab) == []


def test_after_delete_no_plan_is_returned_and_deleting_again_is_fine(collab):
    day = first_day(collab)
    collab.as_(collab.owner).post(url(collab, day))
    assert my_plan(collab, collab.owner, day) is not None
    assert collab.as_(collab.owner).delete(url(collab, day)).status_code == 204
    assert my_plan(collab, collab.owner, day) is None
    assert collab.as_(collab.owner).delete(url(collab, day)).status_code == 204
    assert plan_docs(collab) == []


def test_creating_twice_keeps_the_existing_plan(collab):
    day = first_day(collab)
    collab.as_(collab.owner).post(url(collab, day))
    collab.as_(collab.owner).put(url(collab, day), json={"activities": []})
    again = collab.as_(collab.owner).post(url(collab, day))
    assert again.status_code == 201 and again.json()["activities"] == []


def test_removing_a_member_deletes_their_plans_only(collab):
    days = [d["date"] for d in collab.days()]
    for uid in (collab.owner, collab.editor):
        for day in days[:2]:
            assert collab.as_(uid).post(url(collab, day)).status_code == 201

    assert collab.as_(collab.owner).delete(f"/trips/{collab.trip_id}/members/{collab.editor}").status_code == 200

    assert sorted(plan_docs(collab)) == sorted(f"{collab.owner}_{d}" for d in days[:2])


def test_deleting_an_account_deletes_its_plans_on_shared_and_solo_trips(collab):
    day = first_day(collab)
    for uid in (collab.owner, collab.editor):
        collab.as_(uid).post(url(collab, day))

    account_deletion._delete_trips(collab.db, collab.editor)  # B leaves the shared trip
    assert plan_docs(collab) == [f"{collab.owner}_{day}"]

    account_deletion._delete_trips(collab.db, collab.owner)  # A was the only one left: the trip goes, plans too
    assert not collab.db.collection("trips").document(collab.trip_id).get().exists
    assert plan_docs(collab) == []


def test_deleting_the_trip_deletes_everyones_plans(collab):
    day = first_day(collab)
    for uid in (collab.owner, collab.editor):
        collab.as_(uid).post(url(collab, day))
    assert collab.as_(collab.owner).delete(f"/trips/{collab.trip_id}").status_code == 204
    assert plan_docs(collab) == []


def test_group_changes_after_creation_dont_alter_my_plan(collab):
    day = first_day(collab)
    collab.as_(collab.editor).post(url(collab, day))
    mine = my_plan(collab, collab.editor, day)

    edit = collab.days()
    edit[0]["activities"].append(collab.suggestion())  # the owner changes the group's day 1
    assert collab.put_days(collab.owner, edit, collab.version).status_code == 200
    assert group_visits(collab, day) != visits(mine)

    assert my_plan(collab, collab.editor, day) == mine


def test_a_regenerated_stop_is_flagged_and_a_missing_day_is_ignored(collab):
    day = first_day(collab)
    collab.as_(collab.owner).post(url(collab, day))
    days = collab.db.collection("trips").document(collab.trip_id).collection("days")
    stored = days.document(day).get().to_dict()

    days.document(day).update({"stopName": "Somewhere else"})
    plan = my_plan(collab, collab.owner, day)
    assert plan["stopChanged"] is True and plan["groupStopName"] == "Somewhere else" and plan["stopName"] != "Somewhere else"

    days.document(day).delete()  # the day no longer exists: no error, no plan, and no way to edit it
    assert collab.as_(collab.owner).get(url(collab)).status_code == 200
    assert my_plan(collab, collab.owner, day) is None
    assert collab.as_(collab.owner).post(url(collab, day)).status_code == 404
    assert collab.as_(collab.owner).put(url(collab, day), json={"activities": []}).status_code == 404

    days.document(day).set(stored)  # the date is back: so is the plan
    assert my_plan(collab, collab.owner, day) is not None


def test_a_plan_can_only_hold_places_from_the_plan_or_the_trips_pool(collab):
    day = first_day(collab)
    collab.as_(collab.owner).post(url(collab, day))
    fake = {"placeId": "not-in-this-trip", "name": "Made up", "startTime": "22:00", "endTime": "22:30"}
    res = collab.as_(collab.owner).put(url(collab, day), json={"activities": [fake]})
    assert res.status_code == 422 and res.json()["error"]["code"] == "PLAN_EDIT_INVALID"

    twice = collab.suggestion()
    res = collab.as_(collab.owner).put(url(collab, day), json={"activities": [twice, {**twice, "startTime": "23:00", "endTime": "23:30"}]})
    assert res.status_code == 422
    assert len(my_plan(collab, collab.owner, day)["activities"]) == len(group_visits(collab, day))  # nothing was saved


def test_repository_scopes_everything_to_the_uid(emulator_db, unique_uid):
    trip_id = "trip-" + unique_uid
    emulator_db.collection("trips").document(trip_id).set({"id": trip_id})
    from datetime import date as d
    for uid in ("a", "b"):
        repo.plan_ref(emulator_db, trip_id, uid, d(2026, 11, 2)).set({"uid": uid, "dayId": "2026-11-02", "activities": []})
    assert [p["uid"] for p in repo.list_for_user(emulator_db, trip_id, "a")] == ["a"]
    assert repo.delete_for_user(emulator_db, trip_id, "a") == 1
    assert repo.get(emulator_db, trip_id, "b", d(2026, 11, 2)) is not None
    assert repo.get(emulator_db, trip_id, "a", d(2026, 11, 2)) is None
