from __future__ import annotations

import json
from typing import Any

import firebase_admin
from firebase_admin import auth as auth  # re-exported for token verification later
from firebase_admin import credentials, firestore
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings, get_settings

_app: firebase_admin.App | None = None


def service_account_info(settings: Settings) -> dict[str, Any]:
    """The service account from FIREBASE_SERVICE_ACCOUNT_JSON, else from the file at GOOGLE_APPLICATION_CREDENTIALS.

    Errors name the setting to fix and never echo its contents (it holds a private key).
    """
    raw = settings.firebase_service_account_json.get_secret_value().strip()
    if raw:
        try:
            info = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise RuntimeError(
                f"FIREBASE_SERVICE_ACCOUNT_JSON isn't valid JSON (line {exc.lineno}, column {exc.colno}). "
                "Set it to the whole service account file's contents."
            ) from None
        if not isinstance(info, dict) or info.get("type") != "service_account":
            raise RuntimeError(
                'FIREBASE_SERVICE_ACCOUNT_JSON must be a service account JSON ("type": "service_account").'
            )
        return info

    cred_path = settings.credentials_path
    if not cred_path.is_file():
        raise RuntimeError(
            "Firebase Admin credentials not found at "
            f"{cred_path}. Check GOOGLE_APPLICATION_CREDENTIALS in your .env file."
        )
    info = json.loads(cred_path.read_text(encoding="utf-8"))
    if not isinstance(info, dict):
        raise RuntimeError(f"{cred_path} isn't a service account JSON file.")
    return info


def init_app() -> firebase_admin.App:
    """Initialize the Firebase Admin SDK exactly once per process.

    Called from the FastAPI lifespan on startup; safe to call again
    (e.g. from get_db) since it reuses the cached/registered app.
    """
    global _app
    if _app is not None:
        return _app

    try:
        _app = firebase_admin.get_app()
        return _app
    except ValueError:
        pass

    settings = get_settings()
    info = service_account_info(settings)
    cred = credentials.Certificate(info)
    _app = firebase_admin.initialize_app(
        cred,
        {"projectId": settings.firebase_project_id or info.get("project_id")},
    )
    return _app


def get_db() -> FirestoreClient:
    """FastAPI dependency exposing the Firestore client.

    Use via `db: FirestoreClient = Depends(get_db)`. Tests can swap it out
    with `app.dependency_overrides[get_db] = ...`.
    """
    return firestore.client(init_app())
