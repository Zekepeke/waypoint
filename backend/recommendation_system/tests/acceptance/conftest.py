"""Acceptance suite: this sprint's acceptance criteria, each test named for the behavior it checks and grouped by the
criterion it covers. Everything runs against fakes (the parent conftest blocks live HTTP): no API quota is spent.

`trip_api` serves one trip through the real FastAPI routers, with the trip held in memory: reads see what earlier
requests saved, as they would in Firestore."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable, Iterator, Optional
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.tests.fakes.places import FakePlacesClient

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)
OWNER = UserOut(uid="owner-1", username="traveler", email="owner-1@example.com", auth_provider="password",
                created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))

AIRPORT_ORD = {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.9}
AIRPORT_LAX = {"iata": "LAX", "name": "LAX", "latitude": 33.94, "longitude": -118.4}


def flight(airline: str, number: str, price: float = 300.0, depart: str = "2026-12-04T08:05:00",
           arrive: str = "2026-12-04T10:40:00") -> dict[str, Any]:
    """A live flight as the trip stores it (camelCase), with one segment."""
    return {
        "originAirport": AIRPORT_ORD, "destinationAirport": AIRPORT_LAX, "airline": airline, "flightNumber": number,
        "priceUsd": price, "priceFormatted": f"${price:.0f}", "durationText": "4h 35m", "stops": 0,
        "isLive": True, "provider": "ignav",
        "segments": [{"origin": AIRPORT_ORD, "destination": AIRPORT_LAX, "airline": airline, "flightNumber": number,
                      "departingAt": depart, "arrivingAt": arrive, "duration": "4h 35m"}],
    }


def flight_route(*flights: dict[str, Any]) -> dict[str, Any]:
    return {"hasFlight": True, "flight": flights[0], "options": list(flights),
            "additionalSuggestions": list(flights[1:]), "provider": "ignav"}


def trip_doc(**overrides: Any) -> dict[str, Any]:
    """A destination trip to Los Angeles the owner can edit, as Firestore holds it."""
    preferences = {"budget": 2000, **overrides.pop("preferences", {})}
    return {
        "id": "trip-1", "name": "LA", "tripType": "destination", "startDate": "2026-12-04", "endDate": "2026-12-08",
        "isRoundTrip": False, "visibility": "private", "destinationSummary": "Los Angeles, CA",
        "primaryDestination": "Los Angeles, CA", "startingCity": "Chicago, IL",
        "preferences": preferences, "tripMembers": {OWNER.uid: {"role": "owner", "joinedAt": NOW}},
        "createdAt": NOW, "updatedAt": NOW, "version": 0, **overrides,
    }


class TripState:
    """The trip as stored, changed by the requests that save to it."""

    def __init__(self) -> None:
        self.doc: dict[str, Any] = trip_doc()
        self.saved_preferences: list[dict[str, Any]] = []

    def trip(self) -> TripOut:
        return TripOut.model_validate(self.doc)

    def set_preferences(self, db: Any, trip_id: str, changes: dict[str, Any], expected: Any, by: str) -> TripOut:
        self.saved_preferences.append(dict(changes))
        self.doc["preferences"] = {**self.doc["preferences"], **changes}
        self.doc["version"] += 1
        return self.trip()

    def mutate(self, db: Any, trip_id: str, expected: Any, by: Any, apply: Callable[..., dict[str, Any]]) -> int:
        self.doc.update(apply(None, None, self.doc))
        self.doc["version"] += 1
        return self.doc["version"]


@pytest.fixture
def trip_state() -> TripState:
    return TripState()


@pytest.fixture
def trip_api(monkeypatch: pytest.MonkeyPatch, trip_state: TripState, config: Any) -> Iterator[TestClient]:
    db = MagicMock()

    def stored(trip_id: str) -> MagicMock:  # db.collection("trips").document(id).get()
        snap = MagicMock()
        snap.exists = True
        snap.to_dict.return_value = dict(trip_state.doc)
        return snap

    db.collection.return_value.document.return_value.get.side_effect = lambda *a, **k: stored("trip-1")
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db_, trip_id: trip_state.trip())
    monkeypatch.setattr("app.repositories.trips.set_preferences", trip_state.set_preferences)
    monkeypatch.setattr("app.routers.trips.mutate_trip", trip_state.mutate)

    async def fake_places() -> Any:
        yield FakePlacesClient(config)

    app.dependency_overrides[dependencies.require_profile] = lambda: OWNER
    app.dependency_overrides[dependencies.optional_profile] = lambda: OWNER
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[get_places_client] = fake_places
    yield TestClient(app)
    app.dependency_overrides.clear()


def put_preferences(api: TestClient, version: int = 0, **changes: Any) -> Any:
    res = api.put(f"/trips/trip-1/preferences?expectedVersion={version}", json=changes)
    assert res.status_code == 200, res.text
    return res.json()


def only(items: list[Any], pred: Callable[[Any], bool]) -> Optional[Any]:
    found = [i for i in items if pred(i)]
    return found[0] if found else None
