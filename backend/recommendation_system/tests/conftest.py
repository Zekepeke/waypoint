import os

# Must be set before app.main is imported (it reads settings for CORS at import time).
os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", "unused-in-tests.json")
os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-waypoint")

from typing import Iterator

import httpx
import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from recommendation_system.config import RecommenderConfig, get_recommender_config
from recommendation_system.tests.fakes.places import FakePlacesClient


@pytest.fixture(autouse=True)
def _no_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """Tests never call real APIs: any request over a real transport fails loudly.
    httpx.MockTransport (used to test response parsing) is unaffected. Live runs go through cli.py."""

    async def blocked(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Live HTTP call blocked in tests: {request.method} {request.url}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)
    monkeypatch.setenv("GEOAPIF_API_KEY", "")
    monkeypatch.setenv("MAPBOX_API_KEY", "")
    _no_tomtom(monkeypatch)


def _no_tomtom(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real .env may hold a TomTom key; tests that want TomTom pass tomtom_key= themselves."""
    from recommendation_system.config import get_recommender_settings
    from recommendation_system.places.tomtom import reset_tomtom_state

    monkeypatch.setattr(get_recommender_settings(), "tomtom_api_key", None)
    reset_tomtom_state()


@pytest.fixture
def config() -> RecommenderConfig:
    return get_recommender_config()


@pytest.fixture
def fake_client(config: RecommenderConfig) -> FakePlacesClient:
    return FakePlacesClient(config)


@pytest.fixture
def emulator_db() -> Iterator[firestore.Client]:
    """Real Firestore needs the emulator: firebase emulators:start --only firestore."""
    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (start the Firestore emulator)")
    yield firestore.Client(project="demo-waypoint", credentials=AnonymousCredentials())


@pytest.fixture(autouse=True)
def _fresh_rate_limits() -> None:
    from app import rate_limit
    rate_limit.places_window.reset()
    rate_limit.photos_window.reset()
    rate_limit.generation_window.reset()


@pytest.fixture(autouse=True)
def _saves_before_responding(monkeypatch: pytest.MonkeyPatch) -> None:
    """TestClient runs each request on an event loop that ends with it, so a save left running after the response
    would never finish: tests save before answering, as generate_for_trip does when called directly."""
    from app.services.hotels import stay_search
    from recommendation_system.api import service
    monkeypatch.setattr(service, "DEFER_SAVES", False)
    monkeypatch.setattr(stay_search, "PREFETCH_AFTER_GENERATION", False)  # and look for no hotels after generating


@pytest.fixture(autouse=True)
def _fresh_route_caches() -> None:
    """Routes and areas are remembered across requests; each test mocks its own."""
    from recommendation_system.places.opendata import clear_route_caches
    clear_route_caches()


@pytest.fixture(autouse=True)
def _fresh_weather_state() -> None:
    """Forecasts and Open-Meteo outages are remembered across requests; each test mocks its own."""
    from app.services.weather import reset_weather_state
    reset_weather_state()
