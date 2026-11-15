"""A generation that fails on our side (the place search is down, the planner breaks) through the real route on the
Firestore emulator: the traveler gets 502 plan_generation_failed, and the plan they had, its search and the trip's
version are left exactly as they were. Nothing made up is ever saved in its place."""

from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
from typing import Any, Iterator

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.errors import PlacesUnavailable
from app.firebase import get_db
from app.main import app
from app.repositories import trips as trips_repo
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut
from recommendation_system import engine
from recommendation_system.api import service
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.config import get_recommender_config
from recommendation_system.storage import repository as plan_repo
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


class Trip:
    """A trip with a real generated plan, and the owner's client for the real routes."""

    def __init__(self, db: Any, uid: str) -> None:
        self.db = db
        db.collection("users").document(uid).set({
            "username": f"u{uid[-10:]}".replace("-", "_"), "email": f"{uid}@example.com",
            "authProvider": "password", "photoUrl": None, "createdAt": T0})
        owner = UserOut(uid=uid, username="o", email=f"{uid}@example.com", auth_provider="password", created_at=T0)
        payload = TripCreate(name="Barcelona", trip_type="destination", start_date=date(2026, 11, 2),
                             end_date=date(2026, 11, 4), primary_destination="Barcelona", preferences={"budget": 1000})
        self.id = trips_repo.create_trip(db, caller=owner, payload=payload).id
        config = get_recommender_config()

        async def fake_places() -> Any:
            yield FakePlacesClient(config)

        app.dependency_overrides[dependencies.require_profile] = lambda: owner
        app.dependency_overrides[dependencies.optional_profile] = lambda: owner  # reads check the token themselves
        app.dependency_overrides[get_db] = lambda: db
        app.dependency_overrides[get_places_client] = fake_places
        self.api = TestClient(app)

    @property
    def version(self) -> int:
        return int(self.db.collection("trips").document(self.id).get().to_dict().get("version") or 0)

    def generate(self, body: dict[str, Any]) -> Any:
        return self.api.post(f"/trips/{self.id}/generate?expectedVersion={self.version}", json=body)

    def stored(self) -> dict[str, Any]:
        """Everything a generation writes: the days, the pool and the run's metadata."""
        latest = plan_repo.load_latest(self.db, self.id) or {}
        return {
            "days": [d.model_dump(mode="json") for d in plan_repo.load_days(self.db, self.id)],
            "pool": sorted(r.place_id for r in plan_repo.load_recommendations(self.db, self.id)),
            "generatedAt": latest.get("generatedAt"),
            "fingerprint": latest.get("searchFingerprint"),
        }


@pytest.fixture
def trip(emulator_db: Any) -> Iterator[Trip]:
    made = Trip(emulator_db, f"gen-fail-{datetime.now(timezone.utc).timestamp():.0f}-{id(emulator_db)}")
    yield made
    app.dependency_overrides.clear()


def _body(request: Any) -> dict[str, Any]:
    return request.model_dump(by_alias=True, mode="json", exclude={"must_visit"})


@pytest.mark.parametrize("failure", [RuntimeError("planner broke"), PlacesUnavailable()],
                         ids=["planner_error", "places_unavailable"])
@pytest.mark.parametrize("request_of", [make_request, road_trip_request], ids=["destination", "road_trip"])
def test_a_failed_generation_is_a_502_and_keeps_the_plan_the_trip_had(trip, monkeypatch, failure, request_of):
    first = trip.generate(_body(request_of()))
    assert first.status_code == 200, first.text
    before, version = trip.stored(), trip.version
    assert before["days"] and before["pool"]

    async def fails(*args: Any, **kwargs: Any) -> Any:
        raise failure

    monkeypatch.setattr(engine, "generate", fails)
    res = trip.generate(_body(request_of(refreshSearch=True)))

    assert res.status_code == 502, res.text
    assert res.json()["error"]["code"] == "plan_generation_failed"
    assert res.json()["error"]["message"] == "We couldn't generate your plan. Try again."
    assert trip.stored() == before
    assert trip.version == version


def test_a_trip_whose_first_generation_fails_has_no_plan_saved(trip, monkeypatch):
    async def fails(*args: Any, **kwargs: Any) -> Any:
        raise RuntimeError("search down")

    monkeypatch.setattr(engine, "generate", fails)
    res = trip.generate(_body(make_request()))

    assert res.status_code == 502, res.text
    assert plan_repo.load_latest(trip.db, trip.id) is None
    assert plan_repo.load_days(trip.db, trip.id) == []
    assert trip.version == 0
    assert not asyncio.run(service.wait_for_pending_save(trip.id))
