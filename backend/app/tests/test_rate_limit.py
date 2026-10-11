from __future__ import annotations

from typing import Iterator

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.config import Settings, get_settings
from app.dependencies import get_places_service
from app.errors import RateLimited
from app.main import app
from app.rate_limit import SlidingWindow
from app.schemas.users import UserOut
from app.services.places import PlacesService


def test_sliding_window_allows_the_limit_then_refuses_until_calls_age_out():
    window = SlidingWindow(60.0)
    for t in range(3):
        window.hit("user:a", 3, now=float(t))
    with pytest.raises(RateLimited):
        window.hit("user:a", 3, now=10.0)
    window.hit("user:b", 3, now=10.0)  # counted per caller
    window.hit("user:a", 3, now=60.5)  # the first call aged out


@pytest.fixture
def client() -> Iterator[TestClient]:
    unconfigured = PlacesService(geoapify_key="")  # answers [] without calling out
    app.dependency_overrides[get_places_service] = lambda: unconfigured
    app.dependency_overrides[get_settings] = lambda: Settings(
        google_application_credentials="x", firebase_project_id="x", places_requests_per_minute=2)
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_place_search_needs_a_signed_in_user(client: TestClient):
    res = client.get("/places/search", params={"query": "Rome"})
    assert res.status_code == 401


def test_place_search_is_rate_limited_per_user(client: TestClient):
    app.dependency_overrides[dependencies.require_profile] = lambda: UserOut(
        uid="uid-1", username="ryan", email="r@example.com", auth_provider="password",
        created_at="2026-01-01T00:00:00Z")
    assert [client.get("/places/search", params={"query": "Rome"}).status_code for _ in range(2)] == [200, 200]
    res = client.get("/places/search", params={"query": "Rome"})
    assert res.status_code == 429 and res.json()["error"]["code"] == "RATE_LIMITED"
