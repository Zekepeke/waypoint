from concurrent.futures import ThreadPoolExecutor

import pytest
from google.api_core import exceptions as gcp_exceptions

from app.routers import users as users_router
from app.tests.conftest import make_user


# ---- no emulator needed -------------------------------------------------

def test_post_user_without_token_is_401():
    from fastapi.testclient import TestClient

    from app.main import app

    res = TestClient(app).post("/user", json={"username": "ryan_s"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


@pytest.mark.parametrize("bad", ["ab", "a" * 21, "_abc", "has space", "__x__", "a/b", "..", ""])
def test_invalid_username_is_422(monkeypatch, bad):
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app

    app.dependency_overrides[dependencies.verify_token_checked] = lambda: make_user()
    app.dependency_overrides[get_db] = lambda: None  # FastAPI resolves deps even when the body is invalid
    try:
        res = TestClient(app).post("/user", json={"username": bad})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 422
    body = res.json()["error"]
    assert body["code"] == "INVALID_USERNAME"
    assert body["field"] == "username"


def test_firestore_outage_is_503(monkeypatch):
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app

    def boom(*a, **k):
        raise gcp_exceptions.ServiceUnavailable("firestore down")

    monkeypatch.setattr(users_router.users_service, "register_user", boom)
    app.dependency_overrides[dependencies.verify_token_checked] = lambda: make_user()
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app, raise_server_exceptions=False).post("/user", json={"username": "ryan_s"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


# ---- POST /user must reject a revoked, disabled or deleted account's token ----

@pytest.mark.parametrize("exc_name", ["RevokedIdTokenError", "UserDisabledError", "UserNotFoundError"])
def test_post_user_rejects_revoked_or_deleted_users_token(monkeypatch, exc_name):
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app

    def verify(token, app=None, check_revoked=False):
        if check_revoked:  # only the revocation check can tell a deleted user from a live one
            raise getattr(dependencies.auth, exc_name)("gone")
        return {"uid": "u", "email": "u@example.com", "firebase": {"sign_in_provider": "password"}}

    def must_not_register(*a, **k):
        raise AssertionError("a profile was created for a revoked or deleted user")

    monkeypatch.setattr(dependencies.auth, "verify_id_token", verify)
    monkeypatch.setattr(dependencies, "init_app", lambda: None)
    monkeypatch.setattr(users_router.users_service, "register_user", must_not_register)
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app).post("/user", json={"username": "ryan_s"}, headers={"Authorization": "Bearer t"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


# ---- GET /user/me (no emulator: the repository lookup is stubbed) ------

def _get_me(monkeypatch, profile, *, as_user=True):
    from datetime import datetime, timezone

    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.users import UserOut

    monkeypatch.setattr(
        users_router.users_service.users_repo,
        "get_user",
        lambda db, uid: UserOut(
            uid=uid, username="ryan_s", email="uid-1@example.com", auth_provider="password",
            photo_url=None, created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
        ) if profile else None,
    )
    app.dependency_overrides[get_db] = lambda: None
    if as_user:
        app.dependency_overrides[dependencies.verify_token] = lambda: make_user()
    try:
        return TestClient(app).get("/user/me")
    finally:
        app.dependency_overrides.clear()


def test_get_me_returns_profile(monkeypatch):
    res = _get_me(monkeypatch, profile=True)
    assert res.status_code == 200
    body = res.json()
    assert body["uid"] == "uid-1"
    assert body["username"] == "ryan_s"
    assert body["authProvider"] == "password"


def test_get_me_without_profile_is_404_profile_incomplete(monkeypatch):
    res = _get_me(monkeypatch, profile=False)
    assert res.status_code == 404
    assert res.json()["error"]["code"] == "PROFILE_INCOMPLETE"


def test_get_me_without_token_is_401(monkeypatch):
    res = _get_me(monkeypatch, profile=True, as_user=False)
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_patch_me_without_token_is_401():
    from fastapi.testclient import TestClient
    from app.main import app

    res = TestClient(app).patch("/user/me", json={"username": "new_name"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_patch_me_invalid_username_is_422():
    from fastapi.testclient import TestClient
    from app import dependencies
    from app.firebase import get_db
    from app.main import app

    app.dependency_overrides[dependencies.verify_token] = lambda: make_user()
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app).patch("/user/me", json={"username": "ab"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 422
    assert res.json()["error"]["code"] == "INVALID_USERNAME"


def test_patch_me_success(monkeypatch):
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.users import UserOut, UserPreferences

    monkeypatch.setattr(
        users_router.users_service.users_repo,
        "update_user",
        lambda db, uid, username, preferences, payment_handles=None: UserOut(
            uid=uid,
            username=username or "ryan_s",
            email="uid-1@example.com",
            auth_provider="password",
            photo_url=None,
            created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
            preferences=UserPreferences.model_validate(preferences) if preferences else None,
        ),
    )
    app.dependency_overrides[dependencies.verify_token] = lambda: make_user()
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app).patch(
            "/user/me",
            json={
                "username": "new_name",
                "preferences": {
                    "styles": ["sightseeing", "food"],
                    "accommodations": ["Hotel", "Resort"],
                    "preferredAirline": "Delta Air Lines",
                    "suggestHotels": False,
                    "suggestTransport": False,
                },
            },
        )
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 200
    body = res.json()
    assert body["username"] == "new_name"
    assert body["preferences"]["styles"] == ["sightseeing", "food"]
    assert body["preferences"]["accommodations"] == ["Hotel", "Resort"]
    assert body["preferences"]["preferredAirline"] == "Delta Air Lines"
    assert body["preferences"]["suggestHotels"] is False
    assert body["preferences"]["suggestTransport"] is False



def test_get_me_with_invalid_token_is_401(monkeypatch):
    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app

    def reject(*a, **k):
        raise dependencies.auth.InvalidIdTokenError("bad")

    monkeypatch.setattr(dependencies.auth, "verify_id_token", reject)
    monkeypatch.setattr(dependencies, "init_app", lambda: None)
    app.dependency_overrides[get_db] = lambda: None
    try:
        res = TestClient(app).get("/user/me", headers={"Authorization": "Bearer nope"})
    finally:
        app.dependency_overrides.clear()
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


# ---- Firestore emulator -------------------------------------------------

def test_register_creates_profile_and_reservation(api, emulator_db, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    res = api.post("/user", json={"username": unique_name.upper()})  # normalized to lowercase
    assert res.status_code == 201
    body = res.json()
    assert body["uid"] == unique_uid
    assert body["username"] == unique_name
    assert body["email"] == f"{unique_uid}@example.com"
    assert body["authProvider"] == "password"
    assert body["photoUrl"] is None
    assert "createdAt" in body

    assert emulator_db.collection("users").document(unique_uid).get().exists
    assert emulator_db.collection("usernames").document(unique_name).get().to_dict()["uid"] == unique_uid


def test_body_cannot_override_token_derived_fields(api, unique_uid, unique_name):
    api.as_user(make_user(unique_uid, provider="google.com"))
    res = api.post(
        "/user",
        json={"username": unique_name, "authProvider": "password", "email": "evil@example.com"},
    )
    assert res.status_code == 201
    assert res.json()["authProvider"] == "google.com"
    assert res.json()["email"] == f"{unique_uid}@example.com"


def test_same_username_retry_is_idempotent_200(api, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    assert api.post("/user", json={"username": unique_name}).status_code == 201
    again = api.post("/user", json={"username": unique_name})
    assert again.status_code == 200
    assert again.json()["username"] == unique_name


def test_second_username_for_same_uid_is_409_and_reserves_nothing(api, emulator_db, unique_uid, unique_name):
    api.as_user(make_user(unique_uid))
    assert api.post("/user", json={"username": unique_name}).status_code == 201
    other = unique_name + "x"
    res = api.post("/user", json={"username": other})
    assert res.status_code == 409
    assert res.json()["error"]["code"] == "USER_ALREADY_EXISTS"
    assert not emulator_db.collection("usernames").document(other).get().exists


def test_taken_username_is_409_and_creates_no_profile(api, emulator_db, unique_name):
    api.as_user(make_user("owner-" + unique_name))
    assert api.post("/user", json={"username": unique_name}).status_code == 201

    loser = "loser-" + unique_name
    api.as_user(make_user(loser))
    res = api.post("/user", json={"username": unique_name})
    assert res.status_code == 409
    assert res.json()["error"] == {
        "code": "USERNAME_TAKEN",
        "message": "That username is taken. Choose a different username.",
        "field": "username",
    }
    assert not emulator_db.collection("users").document(loser).get().exists

    # Same token, different name: the retry path the register page relies on.
    res = api.post("/user", json={"username": unique_name + "2"})
    assert res.status_code == 201


def test_concurrent_registrations_for_one_name_have_exactly_one_winner(emulator_db, unique_name):
    from app.repositories import users as repo
    from app.errors import UsernameTaken

    def attempt(i: int) -> str:
        try:
            repo.create_user_with_username(
                emulator_db,
                uid=f"race-{unique_name}-{i}",
                username=unique_name,
                email=f"{i}@example.com",
                auth_provider="password",
                photo_url=None,
            )
            return "won"
        except UsernameTaken:
            return "taken"

    with ThreadPoolExecutor(max_workers=8) as pool:
        results = list(pool.map(attempt, range(8)))

    assert results.count("won") == 1
    assert results.count("taken") == 7
    winner = emulator_db.collection("usernames").document(unique_name).get().to_dict()["uid"]
    profiles = [
        i for i in range(8)
        if emulator_db.collection("users").document(f"race-{unique_name}-{i}").get().exists
    ]
    assert profiles == [int(winner.rsplit("-", 1)[1])]


def test_availability(api, unique_name):
    assert api.get(f"/usernames/{unique_name}/available").json() == {"username": unique_name, "available": True}
    api.as_user(make_user("avail-" + unique_name))
    api.post("/user", json={"username": unique_name})
    assert api.get(f"/usernames/{unique_name}/available").json()["available"] is False
    assert api.get("/usernames/ab/available").status_code == 422


def test_require_profile_blocks_orphan_and_allows_registered(api, unique_uid, unique_name):
    from fastapi import Depends

    from app.dependencies import require_profile
    from app.main import app
    from app.schemas.users import UserOut

    @app.get("/_probe_profile")
    def probe(profile: UserOut = Depends(require_profile)):
        return {"username": profile.username}

    try:
        api.as_user(make_user(unique_uid))
        res = api.get("/_probe_profile")
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "PROFILE_INCOMPLETE"

        api.post("/user", json={"username": unique_name})
        assert api.get("/_probe_profile").json() == {"username": unique_name}
    finally:
        app.router.routes[:] = [r for r in app.router.routes if getattr(r, "path", "") != "/_probe_profile"]


def test_search_users_without_token_is_401():
    from fastapi.testclient import TestClient
    from app.main import app

    res = TestClient(app).get("/users/search?q=test")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_search_users_success(monkeypatch):
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.users import UserOut, UserSearchResult
    from app.services import members as members_service

    caller = UserOut(
        uid="caller-uid",
        username="caller",
        email="caller@example.com",
        auth_provider="password",
        created_at=datetime.now(timezone.utc),
    )
    app.dependency_overrides[dependencies.verify_token] = lambda: make_user("caller-uid")
    app.dependency_overrides[dependencies.require_profile] = lambda: caller
    app.dependency_overrides[get_db] = lambda: None

    mock_results = [
        UserSearchResult(uid="target-1", username="alex_traveler"),
        UserSearchResult(uid="target-2", username="alex_smith", invited=True),
    ]
    monkeypatch.setattr(members_service, "search_users", lambda db, caller, q, trip_id: mock_results)

    try:
        res = TestClient(app).get("/users/search?q=alex")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 2
        assert data[0]["username"] == "alex_traveler"
        assert data[0] == {"uid": "target-1", "username": "alex_traveler", "invited": False}  # no email
        assert data[1]["invited"] is True
    finally:
        app.dependency_overrides.clear()


def test_patch_me_saves_payment_handles_tidied(monkeypatch):
    from datetime import datetime, timezone
    from fastapi.testclient import TestClient
    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.users import PaymentHandles, UserOut

    saved: dict = {}

    def update_user(db, uid, username, preferences, payment_handles=None):  # type: ignore[no-untyped-def]
        saved["handles"] = payment_handles
        return UserOut(uid=uid, username="ryan_s", email="uid-1@example.com", auth_provider="password",
                       created_at=datetime(2026, 1, 1, tzinfo=timezone.utc),
                       payment_handles=PaymentHandles.model_validate(payment_handles or {}))

    monkeypatch.setattr(users_router.users_service.users_repo, "update_user", update_user)
    app.dependency_overrides[dependencies.verify_token] = lambda: make_user()
    app.dependency_overrides[get_db] = lambda: None
    try:
        client = TestClient(app)
        res = client.patch("/user/me", json={"paymentHandles": {"venmo": "@ryan-s", "paypal": "paypal.me/ryans"}})
        assert res.status_code == 200, res.text
        assert saved["handles"] == {"venmo": "ryan-s", "paypal": "ryans"}
        assert res.json()["paymentHandles"] == {"venmo": "ryan-s", "paypal": "ryans"}
        bad = client.patch("/user/me", json={"paymentHandles": {"venmo": "no"}})
        assert bad.status_code == 422
    finally:
        app.dependency_overrides.clear()
