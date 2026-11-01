"""memberIds stays in step with tripMembers, the members/{uid} docs and the legacy lists (Story 11).

The write paths, My Trips and the backfill run on the Firestore emulator; the backfill's planning is plain logic."""

import importlib.util
from datetime import date, datetime, timezone
from pathlib import Path

import pytest
from google.cloud.firestore import DELETE_FIELD

from app.repositories import trip_membership, trips as trips_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)

_SCRIPT = Path(__file__).resolve().parents[3] / "scripts" / "backfill_member_ids.py"
_spec = importlib.util.spec_from_file_location("backfill_member_ids", _SCRIPT)
backfill = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(backfill)


def user(uid: str) -> UserOut:
    return UserOut(uid=uid, username=uid.lower(), email=f"{uid}@example.com", auth_provider="password", created_at=T0)


def add_editor(db, trip_id: str, uid: str) -> None:
    now = datetime.now(timezone.utc)
    member = {"userId": uid, "username": uid.lower(), "role": "editor", "joinedAt": now, "sharingLocation": False,
              "lastLatitude": None, "lastLongitude": None}
    batch = db.batch()
    write_member_added(batch, db.collection("trips").document(trip_id), uid, member, now)
    batch.commit()


def new_trip(db, owner: str, editors: list[str] | None = None, shared_user_ids: list[str] | None = None):
    payload = TripCreate(
        name="Trip", trip_type="destination", start_date=date(2026, 8, 1), end_date=date(2026, 8, 7),
        primary_destination="Rome", shared_user_ids=shared_user_ids or [], preferences={"budget": 1000},
    )
    trip = trips_repo.create_trip(db, caller=user(owner), payload=payload)
    for uid in editors or []:
        add_editor(db, trip.id, uid)
    return trip


def raw(db, trip_id: str) -> dict:
    return db.collection("trips").document(trip_id).get().to_dict()


def member_docs(db, trip_id: str) -> dict[str, dict]:
    return {s.id: s.to_dict() for s in db.collection("trips").document(trip_id).collection("members").stream()}


def assert_in_step(db, trip_id: str, expected_roles: dict[str, str]) -> None:
    data = raw(db, trip_id)
    assert {u: m["role"] for u, m in data["tripMembers"].items()} == expected_roles
    assert sorted(data["memberIds"]) == sorted(expected_roles)
    # The legacy list is still written (create_trip has never put the owner in it) and never names a non-member.
    assert set(data["sharedUserIds"]) <= set(expected_roles)
    assert {u: m["role"] for u, m in member_docs(db, trip_id).items()} == expected_roles


@pytest.fixture
def ids(unique_uid):
    class Ids:
        owner = "owner-" + unique_uid
        a = "a-" + unique_uid
        b = "b-" + unique_uid
    return Ids()


# --- plan_changes (no Firestore) ---

def test_plan_sets_member_ids_from_every_source_and_flags_viewers():
    data = {
        "tripMembers": {"o": {"role": "owner"}, "v": {"role": "viewer"}},
        "sharedUserIds": ["o", "v", "s"],
        "memberUids": ["m"],
    }
    change = backfill.plan_changes(data)
    assert change["memberIds"] == ["m", "o", "s", "v"]
    assert change["viewers"] == ["v"]
    assert change["tripMembers"] is None
    # Named in a legacy list but not in tripMembers: added as editors (the first memberUids entry only if nobody owns).
    assert {u: m["role"] for u, m in change["added"].items()} == {"m": "editor", "s": "editor"}


def test_plan_leaves_a_finished_trip_alone():
    data = {"tripMembers": {"o": {"role": "owner"}, "e": {"role": "editor"}}, "memberIds": ["e", "o"]}
    assert backfill.plan_changes(data) == {"memberIds": None, "viewers": [], "added": {}, "tripMembers": None}


def test_plan_rewrites_the_old_list_form_when_it_has_viewers():
    data = {"tripMembers": [{"userId": "o", "role": "owner"}, {"userId": "v", "role": "viewer"}]}
    change = backfill.plan_changes(data)
    assert change["tripMembers"]["v"]["role"] == "editor"
    assert change["tripMembers"]["o"]["role"] == "owner"


def test_plan_adds_legacy_shared_users_as_editors_joined_when_the_trip_was_created():
    created = datetime(2026, 3, 1, tzinfo=timezone.utc)
    data = {"createdAt": created, "tripMembers": {"o": {"role": "owner"}}, "sharedUserIds": ["s"], "memberIds": ["o"]}
    change = backfill.plan_changes(data)
    assert change["memberIds"] == ["o", "s"]
    assert change["added"]["s"]["role"] == "editor" and change["added"]["s"]["joinedAt"] == created


def test_plan_gives_an_ownerless_legacy_trip_its_first_member_uid_as_owner():
    change = backfill.plan_changes({"memberUids": ["m1", "m2"], "sharedUserIds": ["s"]})
    assert {u: m["role"] for u, m in change["added"].items()} == {"m1": "owner", "m2": "editor", "s": "editor"}


def test_plan_rewrites_the_old_list_form_when_adding_members():
    data = {"tripMembers": [{"userId": "o", "role": "owner"}], "sharedUserIds": ["s"]}
    change = backfill.plan_changes(data)
    assert set(change["tripMembers"]) == {"o", "s"} and change["tripMembers"]["s"]["role"] == "editor"


# --- write paths ---

def test_create_trip_puts_the_creator_in_member_ids(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner"})


def test_create_trip_never_adds_shared_user_ids_as_members(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, shared_user_ids=[ids.a])  # they become invites in the service
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner"})


def test_add_then_remove_member_keeps_every_copy_in_step(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner)

    add_editor(emulator_db, trip.id, ids.a)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner", ids.a: "editor"})
    assert ids.a in raw(emulator_db, trip.id)["sharedUserIds"]

    trips_repo.remove_trip_member(emulator_db, trip.id, ids.a, ids.owner)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner"})


def test_leaving_removes_the_member_everywhere(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, [ids.a])

    outcome, new_owner = trip_membership.leave_trip(emulator_db, trip.id, ids.a)

    assert (outcome, new_owner) == ("member_removed", None)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner"})


def test_leaving_bumps_the_version_and_live_state_without_a_check(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, [ids.a])
    trip_ref = emulator_db.collection("trips").document(trip.id)
    version_before = raw(emulator_db, trip.id).get("version", 0)

    trip_membership.leave_trip(emulator_db, trip.id, ids.a)

    data = raw(emulator_db, trip.id)
    live = trip_ref.collection("live").document("state").get().to_dict()
    assert data["version"] == version_before + 1 and data["updatedBy"] == ids.a
    assert live["version"] == data["version"]


def test_owner_leaving_hands_ownership_on_and_updates_member_ids(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, [ids.a])

    outcome, new_owner = trip_membership.leave_trip(emulator_db, trip.id, ids.owner)

    assert (outcome, new_owner) == ("ownership_transferred", ids.a)
    assert_in_step(emulator_db, trip.id, {ids.a: "owner"})


def test_leave_converts_an_old_list_form_trip_without_losing_members(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, [ids.a])
    ref = emulator_db.collection("trips").document(trip.id)
    ref.update({"tripMembers": [
        {"userId": ids.owner, "role": "owner", "joinedAt": T0},
        {"userId": ids.a, "role": "editor", "joinedAt": T0},
    ]})

    trip_membership.leave_trip(emulator_db, trip.id, ids.a)

    assert list(raw(emulator_db, trip.id)["tripMembers"]) == [ids.owner]
    assert raw(emulator_db, trip.id)["memberIds"] == [ids.owner]


# --- My Trips ---

def test_my_trips_merges_member_ids_and_legacy_trips_without_duplicates(emulator_db, ids):
    by_member_ids = new_trip(emulator_db, ids.owner)
    both = new_trip(emulator_db, ids.owner)  # also found by its tripMembers entry and sharedUserIds
    legacy = new_trip(emulator_db, ids.owner)
    emulator_db.collection("trips").document(legacy.id).update({"memberIds": DELETE_FIELD})
    other = new_trip(emulator_db, ids.a)

    found = [t.id for t in trips_repo.list_user_trips(emulator_db, ids.owner)]

    assert sorted(found) == sorted([by_member_ids.id, both.id, legacy.id])
    assert other.id not in found


def test_my_trips_finds_a_memberuids_only_trip_as_owner(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner)
    ref = emulator_db.collection("trips").document(trip.id)
    ref.update({"memberIds": DELETE_FIELD, "tripMembers": DELETE_FIELD, "sharedUserIds": DELETE_FIELD,
                "memberUids": [ids.owner]})

    [found] = trips_repo.list_user_trips(emulator_db, ids.owner)

    assert found.trip_members[ids.owner].role == "owner"


def test_a_failing_query_is_logged_and_the_others_still_answer(emulator_db, ids, caplog):
    trip = new_trip(emulator_db, ids.owner)

    class Boom:
        def __init__(self, inner): self.inner = inner
        def where(self, *a, **k):
            if k["filter"].field_path == "memberIds":
                raise RuntimeError("index missing")
            return self.inner.where(*a, **k)

    class FakeDb:
        def collection(self, name): return Boom(emulator_db.collection(name))

    with caplog.at_level("WARNING"):
        # where() raises while building the query, so it must be inside the guarded section
        found = trips_repo.list_user_trips(FakeDb(), ids.owner)

    assert [t.id for t in found] == [trip.id]
    assert "memberIds query failed" in caplog.text


# --- backfill ---

def test_backfill_sets_member_ids_converts_viewers_and_is_idempotent(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner, [ids.a])
    ref = emulator_db.collection("trips").document(trip.id)
    ref.update({"memberIds": DELETE_FIELD, f"tripMembers.{ids.a}.role": "viewer"})
    ref.collection("members").document(ids.a).set({"role": "viewer"}, merge=True)

    first = backfill.run(emulator_db, dry_run=True)
    assert raw(emulator_db, trip.id).get("memberIds") is None  # a dry run writes nothing
    assert first["changed"] >= 1

    backfill.run(emulator_db, dry_run=False)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner", ids.a: "editor"})

    again = backfill.run(emulator_db, dry_run=False)
    assert again["changed"] == 0


def test_backfill_adds_legacy_shared_users_to_trip_members(emulator_db, ids):
    trip = new_trip(emulator_db, ids.owner)
    ref = emulator_db.collection("trips").document(trip.id)
    ref.update({"memberIds": DELETE_FIELD, "sharedUserIds": [ids.a]})  # shared with a, who is not in tripMembers

    dry = backfill.run(emulator_db, dry_run=True)
    assert dry["members_added"] >= 1 and ids.a not in raw(emulator_db, trip.id)["tripMembers"]

    backfill.run(emulator_db, dry_run=False)
    assert_in_step(emulator_db, trip.id, {ids.owner: "owner", ids.a: "editor"})
    assert backfill.run(emulator_db, dry_run=False)["changed"] == 0
