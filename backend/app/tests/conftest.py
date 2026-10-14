import os

# Must be set before app.main is imported (it reads settings for CORS at import time).
os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", "unused-in-tests.json")
os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-waypoint")

import uuid
from typing import Iterator

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from app import dependencies
from app.dependencies import AuthenticatedUser
from app.errors import register_error_handlers
from app.firebase import get_db
from app.main import app as real_app


def make_user(uid: str = "uid-1", provider: str = "password", auth_time: int = 1_700_000_000) -> AuthenticatedUser:
    return AuthenticatedUser(
        uid=uid,
        email=f"{uid}@example.com",
        provider=provider,
        photo_url=None,
        auth_time=auth_time,
    )


@pytest.fixture
def emulator_db() -> Iterator[firestore.Client]:
    """Real Firestore transactions need the emulator: firebase emulators:start --only firestore."""
    host = os.environ.get("FIRESTORE_EMULATOR_HOST")
    if not host:
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (start the Firestore emulator)")
    yield firestore.Client(project="demo-waypoint", credentials=AnonymousCredentials())


@pytest.fixture
def api(emulator_db: firestore.Client) -> Iterator[TestClient]:
    """The real app on the emulator, with verify_token replaced per test via api.as_user()."""
    real_app.dependency_overrides[get_db] = lambda: emulator_db
    client = TestClient(real_app)

    def as_user(user: AuthenticatedUser) -> None:
        real_app.dependency_overrides[dependencies.verify_token] = lambda: user
        real_app.dependency_overrides[dependencies.verify_token_checked] = lambda: user

    client.as_user = as_user  # type: ignore[attr-defined]
    yield client
    real_app.dependency_overrides.clear()


@pytest.fixture
def unique_name() -> str:
    return "u_" + uuid.uuid4().hex[:12]


@pytest.fixture
def unique_uid() -> str:
    return "uid-" + uuid.uuid4().hex[:12]


@pytest.fixture
def probe_client() -> TestClient:
    """Tiny app with the real error handlers and dependencies, no Firestore."""
    probe = FastAPI()
    register_error_handlers(probe)

    from fastapi import Depends

    @probe.get("/whoami")
    def whoami(caller: AuthenticatedUser = Depends(dependencies.verify_token)):
        return {"uid": caller.uid, "provider": caller.provider, "email": caller.email}

    @probe.get("/boom")
    def boom():
        raise RuntimeError("secret internal detail")

    return TestClient(probe, raise_server_exceptions=False)


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    from app import rate_limit
    rate_limit.places_window.reset()
    rate_limit.photos_window.reset()
    rate_limit.generation_window.reset()
