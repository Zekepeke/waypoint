"""Story 12 end to end on the Firestore emulator: an editor changes the itinerary through PUT /plan/days and the
trip version moves each time; stale edits are refused and change nothing; only the owner deletes the trip.

Runs the real routes (the `api` fixture), so the plan transaction, the version check and the live/state mirror are
the real thing. The plan comes from the recommender with its fake places client."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from typing import Any

import pytest

from app import dependencies
from app.main import app
from app.repositories import trips as trips_repo, users as users_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut
from app.tests.conftest import make_user
from recommendation_system.api import service
from recommendation_system.config import get_recommender_config
from recommendation_system.storage import repository as plan_repo
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Collab:
    """An owner, an editor and a stranger on one trip that already has a generated plan."""

    def __init__(self, db, api, uid_suffix: str) -> None:
        self.db, self.api = db, api
        self.owner, self.editor, self.stranger = (f"{n}-{uid_suffix}" for n in ("owner", "editor", "stranger"))
        for uid in (self.owner, self.editor, self.stranger):
            db.collection("users").document(uid).set({
                "username": f"u{uid[-10:]}".replace("-", "_"), "email": f"{uid}@example.com",
                "authProvider": "password", "photoUrl": None, "createdAt": T0})
        owner = UserOut(uid=self.owner, username="o", email="o@example.com", auth_provider="password", created_at=T0)
        payload = TripCreate(name="Barcelona", trip_type="destination", start_date=date(2026, 11, 2),
                             end_date=date(2026, 11, 4), primary_destination="Barcelona", preferences={"budget": 1000})
        self.trip_id = trips_repo.create_trip(db, caller=owner, payload=payload).id
        now = datetime.now(timezone.utc)
        batch = db.batch()
        write_member_added(batch, db.collection("trips").document(self.trip_id), self.editor,
                           {"userId": self.editor, "username": "ed", "role": "editor", "joinedAt": now,
                            "sharingLocation": False, "lastLatitude": None, "lastLongitude": None}, now)
        batch.commit()
        config = get_recommender_config()
        asyncio.run(service.generate_for_trip(db, self.trip_id, make_request(), FakePlacesClient(config), config,
                                              updated_by=self.owner))

    def as_(self, uid: str):
        self.api.as_user(make_user(uid))
        # Reads check the bearer token themselves (optional_profile), so the fake sign-in has to cover them too.
        profile = users_repo.get_user(self.db, uid)
        app.dependency_overrides[dependencies.optional_profile] = lambda: profile
        return self.api

    @property
    def version(self) -> int:
        return int(self.db.collection("trips").document(self.trip_id).get().to_dict().get("version") or 0)

    @property
    def live_version(self) -> int:
        return self.db.collection("trips").document(self.trip_id).collection("live").document("state").get().to_dict()["version"]

    def days(self) -> list[dict[str, Any]]:
        """The stored plan in the shape PUT /plan/days takes back."""
        return [{"date": d.date.isoformat(), "activities": [
            {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time, "endTime": a.end_time}
            for a in d.activities]} for d in plan_repo.load_days(self.db, self.trip_id)]

    def suggestion(self) -> dict[str, Any]:
        config = get_recommender_config()
        rec = next(r for r in plan_repo.load_recommendations(self.db, self.trip_id, "suggested")
                   if r.category not in config.meals.categories)
        return {"placeId": rec.place_id, "name": rec.name, "startTime": "22:00", "endTime": "22:30"}

    def put_days(self, uid: str, days: list[dict[str, Any]], expected: int):
        return self.as_(uid).put(f"/trips/{self.trip_id}/plan/days?expectedVersion={expected}", json={"days": days})


@pytest.fixture
def collab(emulator_db, api, unique_uid) -> Collab:
    return Collab(emulator_db, api, unique_uid[-8:])


def place_ids(days: list[dict[str, Any]], day: int) -> list[str | None]:
    return [a["placeId"] for a in days[day]["activities"]]


def test_an_editor_can_add_move_and_remove_an_activity_and_each_save_bumps_the_version(collab):
    start = collab.version
    assert collab.live_version == start
    original = collab.days()
    added = collab.suggestion()
    assert original[0]["activities"][-1]["endTime"] < added["startTime"], "the new visit must fit after the day's last one"

    # add it at the end of day 1
    edit = collab.days()
    edit[0]["activities"].append(added)
    res = collab.put_days(collab.editor, edit, start)
    assert res.status_code == 200, res.text
    assert res.json()["version"] == start + 1
    assert added["placeId"] in place_ids(collab.days(), 0)

    # move it to day 2
    edit = collab.days()
    moved = next(a for a in edit[0]["activities"] if a["placeId"] == added["placeId"])
    edit[0]["activities"].remove(moved)
    edit[1]["activities"].append(moved)
    res = collab.put_days(collab.editor, edit, start + 1)
    assert res.status_code == 200, res.text
    assert res.json()["version"] == start + 2
    now = collab.days()
    assert added["placeId"] not in place_ids(now, 0) and added["placeId"] in place_ids(now, 1)

    # remove it
    edit = collab.days()
    edit[1]["activities"] = [a for a in edit[1]["activities"] if a["placeId"] != added["placeId"]]
    res = collab.put_days(collab.editor, edit, start + 2)
    assert res.status_code == 200, res.text
    assert res.json()["version"] == start + 3
    assert collab.days() == original

    # the trip and its live/state moved together, and the owner sees the editor's version
    assert collab.version == collab.live_version == start + 3
    assert collab.as_(collab.owner).get(f"/trips/{collab.trip_id}").json()["version"] == start + 3


def test_a_stale_plan_edit_is_a_409_with_the_current_version_and_changes_nothing(collab):
    start = collab.version
    first = collab.days()
    first[0]["activities"].append(collab.suggestion())
    assert collab.put_days(collab.owner, first, start).status_code == 200  # the owner saves first

    before = collab.days()
    second = collab.days()
    second[1]["activities"].append(collab.suggestion())
    stale = collab.put_days(collab.editor, second, start)  # the editor still has the old version

    assert stale.status_code == 409
    error = stale.json()["error"]
    assert error["code"] == "trip_conflict" and error["currentVersion"] == start + 1
    assert collab.days() == before
    assert collab.version == collab.live_version == start + 1


def test_a_plan_edit_without_expected_version_is_a_400(collab):
    res = collab.as_(collab.editor).put(f"/trips/{collab.trip_id}/plan/days", json={"days": collab.days()})
    assert res.status_code == 400 and res.json()["error"]["code"] == "expected_version_required"


def test_a_stranger_cant_read_or_edit_the_plan(collab):
    start = collab.version
    edit = collab.days()
    edit[0]["activities"].append(collab.suggestion())
    for res in (collab.put_days(collab.stranger, edit, start),
                collab.as_(collab.stranger).get(f"/trips/{collab.trip_id}/plan"),
                collab.as_(collab.stranger).get(f"/trips/{collab.trip_id}/workspace")):
        assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"
    assert collab.version == start


def test_an_editor_cant_delete_the_trip_but_the_owner_can(collab):
    refused = collab.as_(collab.editor).delete(f"/trips/{collab.trip_id}")
    assert refused.status_code == 403 and refused.json()["error"]["code"] == "owner_only"
    assert collab.as_(collab.owner).get(f"/trips/{collab.trip_id}").status_code == 200

    assert collab.as_(collab.owner).delete(f"/trips/{collab.trip_id}").status_code == 204
    gone = collab.as_(collab.owner).get(f"/trips/{collab.trip_id}")
    assert gone.status_code == 404


def test_a_removed_editor_cant_edit_afterwards(collab):
    start = collab.version
    assert collab.as_(collab.owner).delete(f"/trips/{collab.trip_id}/members/{collab.editor}").status_code == 200
    assert collab.version == start + 1  # removing a member bumps the version

    edit = collab.days()
    edit[0]["activities"].append(collab.suggestion())
    res = collab.put_days(collab.editor, edit, start + 1)
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"
