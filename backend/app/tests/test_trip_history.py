"""Restoring a trip's earlier versions end to end on the Firestore emulator, one test per acceptance criterion and
the cases around them: every edit keeps a version, owners and editors list and preview them without changing the
trip, a restore changes the trip as a new version (so it can be undone), and viewers and visitors can't."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from app import dependencies
from app.main import app
from app.repositories import trips as trips_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import PlaceItem
from app.tests.test_collab_editing import Collab, place_ids


class History(Collab):
    """Collab's trip (an owner, an editor and a stranger; a generated plan) with a viewer as well."""

    def __init__(self, db, api, uid_suffix: str) -> None:
        super().__init__(db, api, uid_suffix)
        self.viewer = f"viewer-{uid_suffix}"
        db.collection("users").document(self.viewer).set({
            "username": f"v{uid_suffix}", "email": f"{self.viewer}@example.com", "authProvider": "password",
            "photoUrl": None, "createdAt": datetime(2026, 1, 1, tzinfo=timezone.utc)})
        now = datetime.now(timezone.utc)
        batch = db.batch()
        write_member_added(batch, db.collection("trips").document(self.trip_id), self.viewer,
                           {"userId": self.viewer, "username": "vi", "role": "viewer", "joinedAt": now,
                            "sharingLocation": False, "lastLatitude": None, "lastLongitude": None}, now)
        batch.commit()

    def versions(self, uid: str) -> list[dict]:
        res = self.as_(uid).get(f"/trips/{self.trip_id}/versions")
        assert res.status_code == 200, res.text
        return res.json()["versions"]

    def preview(self, uid: str, version: int):
        return self.as_(uid).get(f"/trips/{self.trip_id}/versions/{version}")

    def restore(self, uid: str, version: int, expected: int):
        return self.as_(uid).post(f"/trips/{self.trip_id}/versions/{version}/restore?expectedVersion={expected}")

    def name(self) -> str:
        return trips_repo.get_trip(self.db, self.trip_id).name

    def remove_first_stop(self, uid: str) -> list[dict]:
        """An editor's plan edit: day 1 without its first visit. Returns the days as they were before it."""
        before = self.days()
        edited = [dict(d, activities=list(d["activities"])) for d in before]
        edited[0]["activities"] = edited[0]["activities"][1:]
        assert self.put_days(uid, edited, self.version).status_code == 200
        return before


@pytest.fixture
def trip(emulator_db, api, unique_uid) -> History:
    return History(emulator_db, api, unique_uid[-8:])


def test_every_edit_is_listed_newest_first_with_who_made_it_when_and_what_changed(trip):
    removed = trip.days()[0]["activities"][0]["name"]
    trip.remove_first_stop(trip.editor)
    assert trip.as_(trip.owner).put(f"/trips/{trip.trip_id}/name?expectedVersion={trip.version}",
                                    json={"name": "Barcelona again"}).status_code == 200

    versions = trip.versions(trip.editor)
    assert [v["version"] for v in versions] == sorted((v["version"] for v in versions), reverse=True)
    current, plan_edit, planned = versions[0], versions[1], versions[2]
    assert current["isCurrent"] and current["by"] == trip.owner
    assert current["summary"] == ["Renamed the trip to Barcelona again"]
    assert plan_edit["by"] == trip.editor and plan_edit["byName"] == "ed"
    assert plan_edit["summary"] == [f"Removed {removed} from Day 1"]
    assert planned["summary"] == ["Planned the itinerary"] and planned["by"] == trip.owner
    assert versions[-1]["summary"] == ["Created the trip"]
    assert all(v["at"] for v in versions)


def test_previewing_an_earlier_version_shows_how_it_differs_and_changes_nothing(trip):
    before = trip.remove_first_stop(trip.editor)
    version_before = trip.version
    planned = trip.versions(trip.owner)[1]

    res = trip.preview(trip.owner, planned["version"])
    assert res.status_code == 200, res.text
    preview = res.json()
    assert preview["version"]["version"] == planned["version"]
    (day_1,) = preview["days"]
    assert day_1["dayNumber"] == 1
    assert [v["placeId"] for v in day_1["after"]] == place_ids(before, 0)
    assert day_1["after"][0]["change"] == "added"  # in that version, not in the trip now
    # Nothing moved: the trip is as it was.
    assert trip.version == version_before and place_ids(trip.days(), 0) == place_ids(before, 0)[1:]


def test_the_current_version_has_nothing_to_preview_or_restore(trip):
    current = trip.versions(trip.owner)[0]["version"]
    assert trip.preview(trip.owner, current).json()["error"]["code"] == "version_is_current"
    assert trip.restore(trip.owner, current, trip.version).json()["error"]["code"] == "version_is_current"


def test_restoring_changes_the_trip_and_tells_open_planners(trip):
    before = trip.remove_first_stop(trip.editor)
    trip.as_(trip.owner).put(f"/trips/{trip.trip_id}/name?expectedVersion={trip.version}", json={"name": "Renamed"})
    planned = trip.versions(trip.owner)[2]
    start = trip.version

    res = trip.restore(trip.editor, planned["version"], start)
    assert res.status_code == 200, res.text
    assert res.json()["version"] == start + 1 == trip.version
    assert trip.live_version == start + 1  # what other members' open planners listen to
    assert place_ids(trip.days(), 0) == place_ids(before, 0) and trip.name() == "Barcelona"


def test_a_restore_is_a_new_version_and_can_be_undone(trip):
    trip.remove_first_stop(trip.editor)
    edited_days = trip.days()
    listed = trip.versions(trip.owner)
    edited, planned = listed[0], listed[1]
    trip.restore(trip.owner, planned["version"], trip.version)

    after = trip.versions(trip.owner)
    restore = after[0]
    assert restore["isCurrent"] and restore["restoredFrom"] == planned["version"] and restore["by"] == trip.owner
    assert restore["summary"] == ["Restored an earlier version"]
    assert {v["version"] for v in listed} <= {v["version"] for v in after}  # nothing it replaced is gone

    # Undo: restore the version the restore replaced.
    assert trip.restore(trip.owner, edited["version"], trip.version).status_code == 200
    assert place_ids(trip.days(), 0) == place_ids(edited_days, 0)


def test_a_restore_from_an_older_version_of_the_trip_is_refused(trip):
    planned = trip.versions(trip.owner)[0]["version"]
    stale = trip.version
    trip.remove_first_stop(trip.editor)
    days = trip.days()

    res = trip.restore(trip.owner, planned - 1, stale)
    assert res.status_code == 409 and res.json()["error"]["code"] == "trip_conflict"
    assert trip.days() == days


def test_a_restore_without_expected_version_is_a_400(trip):
    trip.remove_first_stop(trip.editor)
    res = trip.as_(trip.owner).post(f"/trips/{trip.trip_id}/versions/0/restore")
    assert res.status_code == 400 and res.json()["error"]["code"] == "expected_version_required"


def test_an_unknown_version_is_a_404(trip):
    trip.remove_first_stop(trip.editor)
    assert trip.preview(trip.owner, 9_999).json()["error"]["code"] == "version_is_current"
    trip.db.collection("trips").document(trip.trip_id).collection("history").document("0").delete()
    assert trip.preview(trip.owner, 0).json()["error"]["code"] == "version_not_found"


def test_viewers_strangers_and_visitors_cant_see_or_restore_versions(trip):
    trip.remove_first_stop(trip.editor)
    trip.db.collection("trips").document(trip.trip_id).update({"isPublic": True, "visibility": "public"})
    start, days = trip.version, trip.days()
    for uid in (trip.viewer, trip.stranger):
        for res in (trip.as_(uid).get(f"/trips/{trip.trip_id}/versions"), trip.preview(uid, 0),
                    trip.restore(uid, 0, start)):
            assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"

    # A visitor to the public trip, not signed in.
    app.dependency_overrides.pop(dependencies.verify_token, None)
    app.dependency_overrides.pop(dependencies.verify_token_checked, None)
    app.dependency_overrides.pop(dependencies.optional_profile, None)
    for res in (trip.api.get(f"/trips/{trip.trip_id}/versions"),
                trip.api.post(f"/trips/{trip.trip_id}/versions/0/restore?expectedVersion={start}")):
        assert res.status_code == 401
    assert trip.version == start and trip.days() == days


def test_an_edit_that_changes_nothing_a_version_holds_doesnt_add_one(trip):
    trip.remove_first_stop(trip.editor)
    count = len(trip.versions(trip.owner))
    trips_repo.remove_trip_member(trip.db, trip.trip_id, trip.viewer, trip.owner)  # bumps, but changes no plan
    trip.as_(trip.owner).put(f"/trips/{trip.trip_id}/name?expectedVersion={trip.version}", json={"name": "Again"})
    versions = trip.versions(trip.owner)
    assert len(versions) == count + 1 and versions[1]["by"] == trip.editor


def test_the_preview_shows_the_versions_own_settings(trip):
    pantheon = {"id": "mv1", "placeId": "wd_Q99309", "name": "Pantheon", "addedBy": trip.owner,
                "addedAt": datetime.now(timezone.utc)}
    trips_repo.add_must_visit(trip.db, trip.trip_id, pantheon, trip.owner, 15)
    without = trip.versions(trip.owner)[1]  # the version before the must-visit was added

    trips_repo.set_excluded_locations(trip.db, trip.trip_id, [PlaceItem(placeId="osm_R1", name="Gràcia")],
                                      trip.version, trip.owner)
    preview = trip.preview(trip.owner, without["version"]).json()
    assert preview["trip"]["mustVisit"] == [] and preview["trip"]["name"] == "Barcelona"
    assert preview["trip"]["excludedLocations"] == [] and preview["trip"]["preferences"]["excludedLocations"] == []
    assert "hotelOptions" not in preview["trip"]
    assert [f["field"] for f in preview["fields"]] == ["mustVisit", "excludedLocations"]
    assert [m.name for m in trips_repo.get_trip(trip.db, trip.trip_id).must_visit] == ["Pantheon"]  # unchanged
