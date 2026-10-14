import pytest
from firebase_admin import auth

from app import dependencies


@pytest.fixture(autouse=True)
def _no_firebase_app(monkeypatch):
    monkeypatch.setattr(dependencies, "init_app", lambda: None)


def _claims(**overrides):
    claims = {
        "uid": "abc",
        "email": "a@example.com",
        "picture": None,
        "auth_time": 1_700_000_000,
        "firebase": {"sign_in_provider": "password"},
    }
    claims.update(overrides)
    return claims


def test_missing_header_is_401(probe_client):
    res = probe_client.get("/whoami")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"
    assert res.headers["www-authenticate"] == "Bearer"


def test_non_bearer_scheme_is_401(probe_client):
    res = probe_client.get("/whoami", headers={"Authorization": "Basic abc"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


@pytest.mark.parametrize(
    "exc",
    [
        auth.InvalidIdTokenError("bad"),
        auth.ExpiredIdTokenError("expired", cause=None),
        auth.RevokedIdTokenError("revoked"),
        ValueError("empty"),
    ],
)
def test_bad_token_is_401(probe_client, monkeypatch, exc):
    def raise_it(*a, **k):
        raise exc

    monkeypatch.setattr(auth, "verify_id_token", raise_it)
    res = probe_client.get("/whoami", headers={"Authorization": "Bearer nope"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_cert_fetch_failure_is_503_not_401(probe_client, monkeypatch):
    def raise_it(*a, **k):
        raise auth.CertificateFetchError("no certs", cause=None)

    monkeypatch.setattr(auth, "verify_id_token", raise_it)
    res = probe_client.get("/whoami", headers={"Authorization": "Bearer t"})
    assert res.status_code == 503
    assert res.json()["error"]["code"] == "SERVICE_UNAVAILABLE"


def test_valid_token_returns_adapted_user(probe_client, monkeypatch):
    monkeypatch.setattr(auth, "verify_id_token", lambda *a, **k: _claims())
    res = probe_client.get("/whoami", headers={"Authorization": "Bearer ok"})
    assert res.status_code == 200
    assert res.json() == {"uid": "abc", "provider": "password", "email": "a@example.com"}


def test_google_provider_is_accepted(probe_client, monkeypatch):
    claims = _claims(firebase={"sign_in_provider": "google.com"}, picture="http://img")
    monkeypatch.setattr(auth, "verify_id_token", lambda *a, **k: claims)
    res = probe_client.get("/whoami", headers={"Authorization": "Bearer ok"})
    assert res.json()["provider"] == "google.com"


@pytest.mark.parametrize(
    "claims",
    [
        _claims(firebase={"sign_in_provider": "anonymous"}),
        _claims(email=None),
        _claims(firebase={}),
    ],
)
def test_unsupported_token_shape_is_401(probe_client, monkeypatch, claims):
    monkeypatch.setattr(auth, "verify_id_token", lambda *a, **k: claims)
    res = probe_client.get("/whoami", headers={"Authorization": "Bearer ok"})
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "INVALID_TOKEN"


def test_unhandled_error_is_500_without_leaking_detail(probe_client):
    res = probe_client.get("/boom")
    assert res.status_code == 500
    assert res.json()["error"]["code"] == "INTERNAL_ERROR"
    assert "secret" not in res.text


# ---- verify_token_checked (POST /user only) ----

def test_checked_variant_asks_firebase_to_check_revocation(monkeypatch):
    seen = {}

    def fake_verify(token, app=None, check_revoked=False):
        seen["check_revoked"] = check_revoked
        return _claims()

    monkeypatch.setattr(dependencies.auth, "verify_id_token", fake_verify)
    from fastapi.security import HTTPAuthorizationCredentials

    creds = HTTPAuthorizationCredentials(scheme="Bearer", credentials="t")
    dependencies.verify_token_checked(creds)
    assert seen["check_revoked"] is True
    dependencies.verify_token(creds)
    assert seen["check_revoked"] is False


@pytest.mark.parametrize(
    "exc",
    [
        auth.RevokedIdTokenError("revoked"),
        auth.UserDisabledError("disabled"),
        auth.UserNotFoundError("deleted account"),
    ],
)
def test_checked_variant_rejects_revoked_disabled_and_deleted(monkeypatch, exc):
    from app.errors import InvalidToken
    from fastapi.security import HTTPAuthorizationCredentials

    def reject(*a, **k):
        raise exc

    monkeypatch.setattr(dependencies.auth, "verify_id_token", reject)
    with pytest.raises(InvalidToken):
        dependencies.verify_token_checked(HTTPAuthorizationCredentials(scheme="Bearer", credentials="t"))
