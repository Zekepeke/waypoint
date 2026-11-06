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
from app.dependencies import get_weather_service
from app.services.weather import WeatherService
from recommendation_system.places.tomtom import TomTomHours
from trip_assistant.api.dependencies import (
    get_attachment_store,
    get_change_store,
    get_conversation_store,
    get_flight_lookup,
    get_json_completer,
    get_llm_client,
    get_place_loader,
    get_place_searcher,
    get_stop_finder,
    get_tomtom,
    get_trip_writer,
)
from trip_assistant.changes.models import PlaceRef, TripFieldChanges
from trip_assistant.changes.repository import InMemoryChangeStore
from trip_assistant.conversations.repository import InMemoryConversationStore
from trip_assistant.llm.fake import ScriptedLLMClient
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import TRIP_ID, Harness, make_profile


@pytest.fixture(autouse=True)
def _no_live_http(monkeypatch: pytest.MonkeyPatch) -> None:
    """No test reaches Groq or any other real API. httpx.MockTransport is unaffected."""

    async def blocked(self: httpx.AsyncHTTPTransport, request: httpx.Request) -> httpx.Response:
        raise RuntimeError(f"Live HTTP call blocked in tests: {request.method} {request.url}")

    monkeypatch.setattr(httpx.AsyncHTTPTransport, "handle_async_request", blocked)


@pytest.fixture(autouse=True)
def _fresh_limits() -> None:
    from app import rate_limit

    rate_limit.chat_window.reset()
    rate_limit.upload_window.reset()
    from trip_assistant.context.snapshot import clear_places_cache
    from trip_assistant.prompts.context_block import clear_rendered
    clear_places_cache()
    clear_rendered()
    from trip_assistant.tools.read.trip_info import clear_flight_cache
    clear_flight_cache()


@pytest.fixture
def harness(monkeypatch: pytest.MonkeyPatch) -> Iterator[Harness]:
    """The real app with Firestore, auth, the conversation store and the model replaced."""
    trips = {TRIP_ID: fx.trip()}
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: trips.get(trip_id))
    # The trip's plan: the fixture Paris trip (trip_fixtures), read where the real code reads Firestore.
    from trip_assistant.context import snapshot as snapshot_module

    async def no_pending_save(trip_id: str) -> None:
        return None

    monkeypatch.setattr(snapshot_module.plan_service, "wait_for_pending_save", no_pending_save)
    monkeypatch.setattr(snapshot_module.plan_repo, "load_latest", lambda db, trip_id: fx.latest())
    monkeypatch.setattr(snapshot_module.plan_repo, "load_days", lambda db, trip_id: fx.days())
    monkeypatch.setattr(snapshot_module.plan_repo, "load_recommendations",
                        lambda db, trip_id, status=None: fx.recommendations())
    store = InMemoryConversationStore()
    llm = ScriptedLLMClient()
    # The plan the change routes read and write (in one "transaction"): the same fixture trip.
    changes = InMemoryChangeStore()
    changes.seed(fx.trip(), fx.days(), fx.latest(), fx.recommendations())
    h = Harness(client=TestClient(app), store=store, llm=llm, trips=trips, changes=changes)

    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(h._current["uid"])
    app.dependency_overrides[get_conversation_store] = lambda: store
    app.dependency_overrides[get_change_store] = lambda: changes
    app.dependency_overrides[get_attachment_store] = lambda: h.attachments
    app.dependency_overrides[get_json_completer] = lambda: h.reader

    async def write(trip_id: str, applied: TripFieldChanges) -> None:
        """The trip's routes and planning again, in memory: settings are stored, and the plan is "made again" by
        moving the same visits onto the new dates."""
        h.trip_writes.append(applied)
        updates: dict[str, object] = {}
        if applied.start_date is not None and applied.end_date is not None:
            updates.update(startDate=applied.start_date.isoformat(), endDate=applied.end_date.isoformat())
        if applied.budget is not None:
            updates["preferences.budget"] = applied.budget
        if applied.pace is not None:
            updates["preferences.pace"] = applied.pace
        if applied.styles is not None:
            updates["preferences.styles"] = updates["preferences.tripStyles"] = applied.styles
        if applied.must_visit is not None:
            updates["mustVisit"] = [{"placeId": m.place_id, "name": m.name} for m in applied.must_visit]
        if applied.excluded is not None:
            updates["excludedLocations"] = updates["preferences.excludedLocations"] = [
                {"placeId": p.place_id, "name": p.name} for p in applied.excluded]
        changes.update_trip(trip_id, updates)
        if h.trip_write_error is not None:  # the settings are written, then planning again fails
            raise h.trip_write_error
        if applied.start_date is not None:
            old = changes.plan(trip_id)
            shift = applied.start_date - old[0].date
            changes.days[trip_id] = {d.date + shift: d.model_copy(update={"date": d.date + shift}) for d in old}
        # Planning again replaces the whole pool, as save_generation does: a new destination's places come in (as
        # suggestions, under Additional Activities), and the places already there are scored again.
        pool = changes.recs.get(trip_id, {})
        if pool:
            first = next(iter(pool.values()))
            pool = {pid: rec.model_copy(update={"rank": rec.rank + 1}) for pid, rec in pool.items()}
            pool["p_uffizi"] = first.model_copy(update={"place_id": "p_uffizi", "name": "Uffizi Gallery",
                                                        "segment": "stop:1", "status": "suggested"})
            changes.recs[trip_id] = pool

    async def find_stop(name: str, near: object = ()) -> PlaceRef | None:
        return PlaceRef(place_id=f"geo_{name.lower()}", name=name) if name.lower() in {"florence", "bologna"} else None

    app.dependency_overrides[get_trip_writer] = lambda: write
    app.dependency_overrides[get_stop_finder] = lambda: find_stop
    app.dependency_overrides[get_place_searcher] = lambda: fx.search_places
    app.dependency_overrides[get_place_loader] = lambda: fx.load_place
    app.dependency_overrides[get_llm_client] = lambda: llm
    app.dependency_overrides[get_weather_service] = lambda: WeatherService(enabled=False)
    app.dependency_overrides[get_tomtom] = lambda: TomTomHours(None)
    app.dependency_overrides[get_flight_lookup] = lambda: (None, False)
    yield h
    app.dependency_overrides.clear()


@pytest.fixture(autouse=True)
def _no_tomtom_in_planning(monkeypatch: pytest.MonkeyPatch) -> None:
    """The real .env may hold a TomTom key: keep the planner's place searches from using it in tests."""
    from recommendation_system.config import get_recommender_settings
    from recommendation_system.places.tomtom import reset_tomtom_state

    monkeypatch.setattr(get_recommender_settings(), "tomtom_api_key", None)
    reset_tomtom_state()
