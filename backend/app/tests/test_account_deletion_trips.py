from datetime import datetime, timedelta, timezone

import pytest

from app.repositories import trip_membership
from app.services import account_deletion

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def _member(role: str, days: int) -> dict:
    return {"role": role, "joinedAt": T0 + timedelta(days=days), "sharingLocation": False,
            "lastLatitude": None, "lastLongitude": None}


def seed_trip(db, trip_id: str, members: dict[str, dict], *, legacy: bool = False) -> None:
    """A trip as create_trip leaves it, plus generated subcollections."""
    trip = db.collection("trips").document(trip_id)
    data = {"id": trip_id, "name": trip_id, "tripMembers": members, "sharedUserIds": list(members)}
    if legacy:
        data["memberUids"] = list(members)
    trip.set(data)
    for uid, m in members.items():
        trip.collection("members").document(uid).set({"userId": uid, "username": uid, "role": m["role"], "joinedAt": m["joinedAt"]})
    trip.collection("recommendations").document("p1").set({"placeId": "p1"})
    trip.collection("days").document("2026-06-01").set({"date": "2026-06-01"})
    trip.collection("generation").document("latest").set({"status": "complete"})


@pytest.fixture
def ids(unique_uid):
    """Distinct uids and trip ids per test; the emulator is shared across runs."""
    class Ids:
        me = "me-" + unique_uid
        a, b, c = ("a-" + unique_uid, "b-" + unique_uid, "c-" + unique_uid)
        def trip(self, n: str) -> str:
            return f"{n}-{unique_uid}"
    return Ids()


def trip_doc(db, trip_id):
    return db.collection("trips").document(trip_id)


def run(db, uid):
    return account_deletion._delete_trips(db, uid)


def test_sole_owner_trip_is_deleted_with_all_subcollections(emulator_db, ids):
    t = ids.trip("solo")
    seed_trip(emulator_db, t, {ids.me: _member("owner", 0)})

    assert run(emulator_db, ids.me) == {"deleted": 1}

    assert not trip_doc(emulator_db, t).get().exists
    for sub in ("members", "recommendations", "days", "generation"):
        assert list(trip_doc(emulator_db, t).collection(sub).stream()) == [], sub


def test_member_is_removed_from_all_places_and_nothing_else_changes(emulator_db, ids):
    t = ids.trip("shared")
    seed_trip(emulator_db, t, {ids.a: _member("owner", 0), ids.me: _member("viewer", 1), ids.b: _member("editor", 2)}, legacy=True)

    assert run(emulator_db, ids.me) == {"member_removed": 1}

    data = trip_doc(emulator_db, t).get().to_dict()
    assert set(data["tripMembers"]) == {ids.a, ids.b}
    assert data["tripMembers"][ids.a]["role"] == "owner"
    assert data["tripMembers"][ids.b]["role"] == "editor"
    assert set(data["sharedUserIds"]) == {ids.a, ids.b}
    assert set(data["memberUids"]) == {ids.a, ids.b}
    members = trip_doc(emulator_db, t).collection("members")
    assert not members.document(ids.me).get().exists
    assert members.document(ids.a).get().to_dict()["role"] == "owner"
    assert len(list(trip_doc(emulator_db, t).collection("recommendations").stream())) == 1


def test_owner_deletion_transfers_trip_to_shared_member(emulator_db, ids):
    """When the owner account is deleted, ownership transfers to a shared member instead of deleting the trip."""
    t = ids.trip("shared_transfer")
    seed_trip(emulator_db, t, {
        ids.me: _member("owner", 0),
        ids.a: _member("viewer", 1),
        ids.b: _member("editor", 2),
    })

    assert run(emulator_db, ids.me) == {"ownership_transferred": 1}

    data = trip_doc(emulator_db, t).get().to_dict()
    assert data["tripMembers"][ids.b]["role"] == "owner"
    assert ids.me not in data["tripMembers"]


def test_owner_transfer_prefers_editor_over_earlier_joined_viewer(emulator_db, ids):
    t = ids.trip("transfer")
    seed_trip(emulator_db, t, {
        ids.me: _member("owner", 0),
        ids.a: _member("viewer", 1),   # joined first, but only a viewer
        ids.b: _member("editor", 5),
        ids.c: _member("editor", 3),   # earliest editor
    })

    assert run(emulator_db, ids.me) == {"ownership_transferred": 1}

    data = trip_doc(emulator_db, t).get().to_dict()
    assert data["tripMembers"][ids.c]["role"] == "owner"
    assert data["tripMembers"][ids.b]["role"] == "editor"
    assert data["tripMembers"][ids.a]["role"] == "viewer"
    assert ids.me not in data["tripMembers"] and ids.me not in data["sharedUserIds"]
    members = trip_doc(emulator_db, t).collection("members")
    assert members.document(ids.c).get().to_dict()["role"] == "owner"
    assert not members.document(ids.me).get().exists


def test_owner_transfer_falls_back_to_earliest_viewer(emulator_db, ids):
    t = ids.trip("viewers")
    seed_trip(emulator_db, t, {
        ids.me: _member("owner", 0), ids.a: _member("viewer", 4), ids.b: _member("viewer", 2),
    })

    run(emulator_db, ids.me)

    data = trip_doc(emulator_db, t).get().to_dict()
    assert data["tripMembers"][ids.b]["role"] == "owner"
    assert data["tripMembers"][ids.a]["role"] == "viewer"
    assert trip_doc(emulator_db, t).collection("members").document(ids.b).get().to_dict()["role"] == "owner"


def test_co_owner_means_no_transfer(emulator_db, ids):
    t = ids.trip("coowner")
    seed_trip(emulator_db, t, {ids.me: _member("owner", 0), ids.a: _member("owner", 1), ids.b: _member("editor", 2)})

    assert run(emulator_db, ids.me) == {"member_removed": 1}
    data = trip_doc(emulator_db, t).get().to_dict()
    assert data["tripMembers"][ids.b]["role"] == "editor"


def test_member_known_only_from_shared_user_ids_can_inherit_ownership(emulator_db, ids):
    t = ids.trip("sharedonly")
    seed_trip(emulator_db, t, {ids.me: _member("owner", 0)})
    trip_doc(emulator_db, t).update({"sharedUserIds": [ids.me, ids.a]})

    run(emulator_db, ids.me)

    data = trip_doc(emulator_db, t).get().to_dict()
    assert data["tripMembers"][ids.a]["role"] == "owner"
    assert trip_doc(emulator_db, t).collection("members").document(ids.a).get().to_dict()["role"] == "owner"


def test_rerun_is_a_no_op(emulator_db, ids):
    solo, shared = ids.trip("solo"), ids.trip("shared")
    seed_trip(emulator_db, solo, {ids.me: _member("owner", 0)})
    seed_trip(emulator_db, shared, {ids.me: _member("owner", 0), ids.a: _member("viewer", 1)})
    run(emulator_db, ids.me)
    after = trip_doc(emulator_db, shared).get().to_dict()

    assert run(emulator_db, ids.me) == {}  # nothing left that mentions the user
    assert trip_doc(emulator_db, shared).get().to_dict() == after
    assert trip_membership.leave_trip(emulator_db, shared, ids.me) == ("not_a_member", None)
    assert trip_membership.leave_trip(emulator_db, solo, ids.me) == ("not_a_member", None)  # trip is gone


def test_other_users_trips_are_untouched(emulator_db, ids):
    mine, theirs = ids.trip("mine"), ids.trip("theirs")
    seed_trip(emulator_db, mine, {ids.me: _member("owner", 0)})
    seed_trip(emulator_db, theirs, {ids.a: _member("owner", 0), ids.b: _member("viewer", 1)})
    before = trip_doc(emulator_db, theirs).get().to_dict()

    run(emulator_db, ids.me)

    assert trip_doc(emulator_db, theirs).get().to_dict() == before
    assert len(list(trip_doc(emulator_db, theirs).collection("recommendations").stream())) == 1


def test_a_query_failure_is_not_swallowed(monkeypatch):
    class Boom:
        def collection(self, name):
            raise RuntimeError("firestore down")

    with pytest.raises(RuntimeError):
        trip_membership.trip_ids_for_user(Boom(), "uid-1")  # type: ignore[arg-type]


def test_full_delete_account_removes_trips_then_profile(api, emulator_db, ids, unique_name, monkeypatch):
    from app.tests.conftest import make_user
    import time

    api.as_user(make_user(ids.me, auth_time=int(time.time())))
    assert api.post("/user", json={"username": unique_name}).status_code == 201
    t = ids.trip("e2e")
    seed_trip(emulator_db, t, {ids.me: _member("owner", 0), ids.a: _member("editor", 1)})
    monkeypatch.setattr(account_deletion, "_delete_auth_user", lambda uid: True)  # no real Firebase Auth here

    assert api.delete("/user/me").status_code == 204

    assert not emulator_db.collection("users").document(ids.me).get().exists
    assert not emulator_db.collection("usernames").document(unique_name).get().exists
    assert trip_doc(emulator_db, t).get().to_dict()["tripMembers"][ids.a]["role"] == "owner"
    assert api.delete("/user/me").status_code == 204  # retry after full success is clean


