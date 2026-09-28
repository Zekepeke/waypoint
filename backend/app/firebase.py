from __future__ import annotations

import firebase_admin
from firebase_admin import auth as auth  # re-exported for token verification later
from firebase_admin import credentials, firestore
from google.cloud.firestore import Client as FirestoreClient

from app.config import get_settings

_app: firebase_admin.App | None = None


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
    cred_path = settings.credentials_path

    if not cred_path.is_file():
        raise RuntimeError(
            "Firebase Admin credentials not found at "
            f"{cred_path}. Check GOOGLE_APPLICATION_CREDENTIALS in your .env file."
        )

    cred = credentials.Certificate(str(cred_path))
    _app = firebase_admin.initialize_app(
        cred,
        {"projectId": settings.firebase_project_id},
    )
    return _app


def get_db() -> FirestoreClient:
    """FastAPI dependency exposing the Firestore client.

    Use via `db: FirestoreClient = Depends(get_db)`. Tests can swap it out
    with `app.dependency_overrides[get_db] = ...`.
    """
    return firestore.client(init_app())
