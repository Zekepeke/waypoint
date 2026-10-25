import os

# Must be set before app.main is imported (it reads settings for CORS at import time).
os.environ.setdefault("GOOGLE_APPLICATION_CREDENTIALS", "unused-in-tests.json")
os.environ.setdefault("FIREBASE_PROJECT_ID", "demo-waypoint")

from collections.abc import Iterator
from unittest.mock import MagicMock

import httpx
import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from trip_assistant.api.dependencies import get_conversation_store, get_llm_client
from trip_assistant.conversations.repository import InMemoryConversationStore
from trip_assistant.llm.fake import ScriptedLLMClient
from trip_assistant.tests.helpers import TRIP_ID, Harness, make_profile, make_trip


@pytest.fixture(autouse=True)
def _no_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches Groq or any other real API. httpx.MockTransport is unaffected."""

    async def blocked(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Live HTTP call blocked in tests: {request.method} {request.url}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    from app import rate_limit
    from trip_assistant.llm.usage import token_budget

    rate_limit.chat_window.reset()
    token_budget.reset()


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """The real app with Firestore, auth, the conversation store and the model replaced."""
    trips = {TRIP_ID: make_trip()}
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: trips.get(trip_id))
    store = InMemoryConversationStore()
    llm = ScriptedLLMClient()
    h = Harness(client=TestClient(app), store=store, llm=llm, trips=trips)

    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(h._current["uid"])
    app.dependency_overrides[get_conversation_store] = lambda: store
    app.dependency_overrides[get_llm_client] = lambda: llm
    yield h
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_tomtom_in_planning(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real .env may hold a TomTom key: keep the planner's place searches from using it in tests."""
    from recommendation_system.config import get_recommender_settings
    from recommendation_system.places.tomtom import reset_tomtom_state

    monkeypatch.setattr(get_recommender_settings(), "tomtom_api_key", None)
    reset_tomtom_state()
