import time

import pytest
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
    assert calls == ["trips", "user_doc", "username", "auth_user"]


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
