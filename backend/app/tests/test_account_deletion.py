import time

import pytest
from google.api_core import exceptions as gcp_exceptions
from fastapi.testclient import TestClient

from app import dependencies
from app.errors import RequiresRecentLogin
from app.firebase import get_db
from app.main import app
from app.services import account_deletion
from app.tests.conftest import make_user


@pytest.fixture
def calls(monkeypatch):
    """Record the order of the deletion steps instead of touching Firestore or Firebase Auth."""
    log: list[str] = []
    repo = account_deletion.users_repo
    monkeypatch.setattr(account_deletion, "_delete_trips", lambda db, uid: log.append("trips"))
    monkeypatch.setattr(account_deletion.invites_repo, "delete_invites_for_user", lambda db, uid: log.append("invites") or 0)
    monkeypatch.setattr(account_deletion.game_repo, "delete_for_user", lambda db, uid: log.append("game"))
    monkeypatch.setattr(repo, "delete_user_doc", lambda db, uid: log.append("user_doc"))
    monkeypatch.setattr(repo, "delete_username_reservations", lambda db, uid: log.append("username") or ["ryan_s"])
    monkeypatch.setattr(account_deletion, "_delete_auth_user", lambda uid: log.append("auth_user") or True)
    return log


def _delete(user):
    app.dependency_overrides[dependencies.verify_token] = lambda: user
    app.dependency_overrides[get_db] = lambda: None
    try:
        return TestClient(app, raise_server_exceptions=False).delete("/user/me")
    finally:
        app.dependency_overrides.clear()


def test_delete_runs_steps_in_order_and_returns_204(calls):
    res = _delete(make_user(auth_time=int(time.time())))
    assert res.status_code == 204
    assert res.content == b""
    assert calls == ["trips", "invites", "game", "user_doc", "username", "auth_user"]


def test_stale_login_is_401_requires_recent_login_and_deletes_nothing(calls):
    res = _delete(make_user(auth_time=int(time.time()) - 10 * 60))
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "REQUIRES_RECENT_LOGIN"
    assert calls == []


def test_login_just_inside_the_window_is_allowed(calls):
    res = _delete(make_user(auth_time=int(time.time()) - account_deletion.RECENT_LOGIN_WINDOW_S + 5))
    assert res.status_code == 204


def test_without_token_is_401():
    res = TestClient(app).delete("/user/me")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_failure_midway_stops_before_auth_user_and_can_be_retried(calls, monkeypatch):
    repo = account_deletion.users_repo
    attempts = {"n": 0}

    def flaky(db, uid):
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise RuntimeError("firestore hiccup")
        calls.append("username")
        return []

    monkeypatch.setattr(repo, "delete_username_reservations", flaky)
    user = make_user(auth_time=int(time.time()))

    assert _delete(user).status_code == 500
    assert "auth_user" not in calls  # the account is still valid, so the user can retry

    assert _delete(user).status_code == 204
    assert calls[-1] == "auth_user"


def test_auth_user_already_gone_is_not_an_error(monkeypatch):
    def gone(uid, app=None):
        raise account_deletion.auth.UserNotFoundError("gone")

    monkeypatch.setattr(account_deletion, "init_app", lambda: None)
    monkeypatch.setattr(account_deletion.auth, "delete_user", gone)
    assert account_deletion._delete_auth_user("uid-1") is False


def test_requires_recent_login_uses_injected_clock():
    with pytest.raises(RequiresRecentLogin):
        account_deletion.delete_account(None, make_user(auth_time=1_000), now=1_000 + 301)  # type: ignore[arg-type]


# ---- Firestore emulator ----

def test_user_doc_and_reservation_removed_even_if_user_doc_already_gone(api, emulator_db, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    assert api.post("/user", json={"username": unique_name}).status_code == 201

    emulator_db.collection("users").document(unique_uid).delete()  # as left by a half-finished earlier attempt
    from app.repositories import users as users_repo

    assert users_repo.delete_username_reservations(emulator_db, unique_uid) == [unique_name]
    assert not emulator_db.collection("usernames").document(unique_name).get().exists
    assert users_repo.delete_username_reservations(emulator_db, unique_uid) == []  # idempotent


def test_reservation_cleanup_leaves_other_users_alone(api, emulator_db, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    api.post("/user", json={"username": unique_name})
    other_name = unique_name + "z"
    emulator_db.collection("usernames").document(other_name).set({"uid": "someone-else"})
    from app.repositories import users as users_repo

    users_repo.delete_username_reservations(emulator_db, unique_uid)
    assert emulator_db.collection("usernames").document(other_name).get().exists


# ---- gaps found in the Phase 4 audit ----

def test_invalid_token_on_delete_is_401_and_deletes_nothing(calls, monkeypatch):
    def reject(*a, **k):
        raise dependencies.auth.InvalidIdTokenError("bad")

    monkeypatch.setattr(dependencies.auth, "verify_id_token", reject)
    monkeypatch.setattr(dependencies, "init_app", lambda: None)
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app).delete("/user/me", headers={"Authorization": "Bearer nope"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"
    assert calls == []


def test_auth_user_is_deleted_by_uid_through_the_admin_sdk(calls, monkeypatch):
    deleted: list[str] = []
    monkeypatch.undo()  # the `calls` stubs would hide the real _delete_auth_user
    monkeypatch.setattr(account_deletion, "_delete_trips", lambda db, uid: None)
    monkeypatch.setattr(account_deletion.invites_repo, "delete_invites_for_user", lambda db, uid: 0)
    monkeypatch.setattr(account_deletion.game_repo, "delete_for_user", lambda db, uid: None)
    monkeypatch.setattr(account_deletion.users_repo, "delete_user_doc", lambda db, uid: None)
    monkeypatch.setattr(account_deletion.users_repo, "delete_username_reservations", lambda db, uid: [])
    monkeypatch.setattr(account_deletion, "init_app", lambda: None)
    monkeypatch.setattr(account_deletion.auth, "delete_user", lambda uid, app=None: deleted.append(uid))

    assert _delete(make_user("uid-9", auth_time=int(time.time()))).status_code == 204
    assert deleted == ["uid-9"]


@pytest.mark.parametrize("failing", ["trips", "invites", "user_doc", "username"])
def test_a_failed_firestore_step_never_reaches_auth_deletion(calls, monkeypatch, failing):
    """Whichever Firestore step breaks, the Auth user survives so the account can be retried."""
    repo = account_deletion.users_repo

    def boom(*a, **k):
        raise gcp_exceptions.ServiceUnavailable("firestore down")

    target = {
        "trips": (account_deletion, "_delete_trips"),
        "invites": (account_deletion.invites_repo, "delete_invites_for_user"),
        "user_doc": (repo, "delete_user_doc"),
        "username": (repo, "delete_username_reservations"),
    }[failing]
    monkeypatch.setattr(*target, boom)

    res = _delete(make_user(auth_time=int(time.time())))

    assert res.status_code == 503  # Firestore outage, retryable
    assert "auth_user" not in calls


def test_delete_trips_transfers_ownership_when_trip_is_shared(monkeypatch):
    deleted = []
    monkeypatch.setattr(account_deletion.personal_plans_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.travel_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.trip_membership, "trip_ids_for_user", lambda db, uid: ["t1"])
    monkeypatch.setattr(account_deletion.trip_membership, "leave_trip", lambda db, tid, uid: ("ownership_transferred", "new_owner"))
    monkeypatch.setattr(account_deletion.trips_repo, "delete_trip", lambda db, tid: deleted.append(tid))

    counts = account_deletion._delete_trips(None, "user-owner")  # type: ignore[arg-type]
    assert counts == {"ownership_transferred": 1}
    assert deleted == []


def test_delete_trips_deletes_trip_when_sole_member(monkeypatch):
    deleted = []
    monkeypatch.setattr(account_deletion.personal_plans_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.travel_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.trip_membership, "trip_ids_for_user", lambda db, uid: ["t1"])
    monkeypatch.setattr(account_deletion.trip_membership, "leave_trip", lambda db, tid, uid: ("sole_member", None))
    monkeypatch.setattr(account_deletion.trips_repo, "delete_trip", lambda db, tid: deleted.append(tid))

    counts = account_deletion._delete_trips(None, "user-owner")  # type: ignore[arg-type]
    assert counts == {"deleted": 1}
    assert deleted == ["t1"]


def test_delete_trips_removes_member_without_deleting_trip_for_collaborator(monkeypatch):
    deleted = []
    monkeypatch.setattr(account_deletion.personal_plans_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.travel_repo, "delete_for_user", lambda db, tid, uid: 0)
    monkeypatch.setattr(account_deletion.trip_membership, "trip_ids_for_user", lambda db, uid: ["t1"])
    monkeypatch.setattr(account_deletion.trip_membership, "leave_trip", lambda db, tid, uid: ("member_removed", None))
    monkeypatch.setattr(account_deletion.trips_repo, "delete_trip", lambda db, tid: deleted.append(tid))

    counts = account_deletion._delete_trips(None, "user-collab")  # type: ignore[arg-type]
    assert counts == {"member_removed": 1}
    assert deleted == []


def test_leave_in_transaction_ownership_transfer(monkeypatch):
    from unittest.mock import MagicMock
    from app.repositories import trip_membership

    tx = MagicMock()
    trip_ref = MagicMock()
    snap = MagicMock()
    snap.exists = True
    snap.to_dict.return_value = {
        "tripMembers": {"owner-1": {"role": "owner"}, "collab-2": {"role": "editor"}},
        "sharedUserIds": ["owner-1", "collab-2"],
    }
    trip_ref.get.return_value = snap

    fn = getattr(trip_membership._leave_in_transaction, "to_wrap", trip_membership._leave_in_transaction)

    # Ownership transfer is enabled: deleting the owner transfers ownership to the next eligible member
    outcome, new_owner = fn(tx, trip_ref, "owner-1")
    assert outcome == "ownership_transferred"
    assert new_owner == "collab-2"

    # Collaborator deleting account returns member_removed (does not delete trip)
    outcome, new_owner = fn(tx, trip_ref, "collab-2")
    assert outcome == "member_removed"
    assert new_owner is None


