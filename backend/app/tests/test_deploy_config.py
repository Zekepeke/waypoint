"""Deployment settings: Firebase credentials from the JSON itself or a file, APP_ENV, and the CORS origins."""

from __future__ import annotations

import json
from collections.abc import Iterator
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import config
from app.config import Settings, get_settings
from app.firebase import service_account_info

ACCOUNT = {"type": "service_account", "project_id": "waypoint-test",
           "private_key": "-----BEGIN PRIVATE KEY-----\nabc\n"}
CREDENTIAL_VARS = ("FIREBASE_SERVICE_ACCOUNT_JSON", "GOOGLE_APPLICATION_CREDENTIALS", "FIREBASE_PROJECT_ID")


@pytest.fixture
def bare_env(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """No credentials from the environment or the repo's .env, and a fresh get_settings() cache."""
    for name in CREDENTIAL_VARS:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


def test_startup_fails_only_without_both_credentials(bare_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    with pytest.raises(RuntimeError, match="FIREBASE_SERVICE_ACCOUNT_JSON .* or GOOGLE_APPLICATION_CREDENTIALS"):
        get_settings()

    monkeypatch.setenv("FIREBASE_SERVICE_ACCOUNT_JSON", json.dumps(ACCOUNT))
    get_settings.cache_clear()
    assert get_settings().firebase_service_account_json.get_secret_value() == json.dumps(ACCOUNT)

    monkeypatch.delenv("FIREBASE_SERVICE_ACCOUNT_JSON")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "backend/serviceAccountKey.json")
    get_settings.cache_clear()
    assert get_settings().credentials_path == config.REPO_ROOT / "backend" / "serviceAccountKey.json"


def test_the_json_is_read_from_the_setting(bare_env: None) -> None:
    settings = Settings(firebase_service_account_json=json.dumps(ACCOUNT),
                        google_application_credentials="no/such.json")
    assert service_account_info(settings) == ACCOUNT  # preferred over the file


def test_the_file_is_read_when_there_is_no_json(bare_env: None, tmp_path: Path) -> None:
    key_file = tmp_path / "key.json"
    key_file.write_text(json.dumps(ACCOUNT))
    assert service_account_info(Settings(google_application_credentials=str(key_file))) == ACCOUNT

    with pytest.raises(RuntimeError, match="credentials not found"):
        service_account_info(Settings(google_application_credentials=str(tmp_path / "missing.json")))


def test_a_bad_json_names_the_setting_without_echoing_the_key(bare_env: None) -> None:
    broken = json.dumps(ACCOUNT)[:-5]
    with pytest.raises(RuntimeError) as bad:
        service_account_info(Settings(firebase_service_account_json=broken))
    assert "FIREBASE_SERVICE_ACCOUNT_JSON isn't valid JSON" in str(bad.value)
    assert "PRIVATE KEY" not in str(bad.value) and bad.value.__cause__ is None

    with pytest.raises(RuntimeError, match="service_account"):
        service_account_info(Settings(firebase_service_account_json='{"type": "authorized_user"}'))


def test_the_json_never_shows_in_the_settings_repr(bare_env: None) -> None:
    settings = Settings(firebase_service_account_json=json.dumps(ACCOUNT))
    assert "PRIVATE KEY" not in repr(settings) and "PRIVATE KEY" not in str(settings.model_dump())


def test_app_env(bare_env: None, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("APP_ENV", raising=False)
    assert Settings().app_env == "development" and not Settings().is_production
    monkeypatch.setenv("APP_ENV", "production")
    assert Settings().is_production
    monkeypatch.setenv("APP_ENV", "prod")  # a typo fails at startup rather than leaving development settings on
    with pytest.raises(ValidationError):
        Settings()


@pytest.mark.parametrize(
    ("origins", "origin", "expected"),
    [
        ("", "http://localhost:3000", ["http://localhost:3000"]),
        ("https://gowaypoint.vercel.app", "http://localhost:3000", ["https://gowaypoint.vercel.app"]),
        (" https://gowaypoint.vercel.app/ , http://localhost:3000,", "", ["https://gowaypoint.vercel.app",
                                                                          "http://localhost:3000"]),
    ],
)
def test_cors_origins(bare_env: None, origins: str, origin: str, expected: list[str]) -> None:
    assert Settings(frontend_origins=origins, frontend_origin=origin).cors_origins == expected
