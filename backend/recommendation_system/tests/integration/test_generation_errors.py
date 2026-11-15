"""What generation does when the plan can't be made: the traveler's own problems come back as errors that say what to
change, and a failure on our side is plan_generation_failed with nothing saved (never a placeholder plan). The route
and the stored plan are covered end to end in test_generation_failure_api.py."""

import asyncio
from datetime import datetime, timezone

import pytest

from app.errors import PlanGenerationFailed, TripTooShort
from recommendation_system import engine
from recommendation_system.api import service
from recommendation_system.config import get_recommender_config
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request, stop
from recommendation_system.tests.integration.test_fast_generation import MemoryStore

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def store(monkeypatch) -> MemoryStore:
    memory = MemoryStore()
    for name in ("save_generation", "load_latest", "load_days", "load_recommendations"):
        monkeypatch.setattr(service.repo, name, getattr(memory, name))
    return memory


def test_a_destination_trip_too_short_for_its_destinations_is_an_error_not_a_placeholder_plan():
    config = get_recommender_config()
    # Two days can't give Barcelona, Paris and the way home a day each.
    request = make_request(startDate="2026-11-02", endDate="2026-11-03", stops=[stop("Barcelona"), stop("Paris")])
    with pytest.raises(TripTooShort) as raised:
        asyncio.run(service.generate_for_trip(None, "trip-1", request, FakePlacesClient(config), config))
    assert "at least 3 days" in str(raised.value)


def test_a_failed_road_trip_search_is_plan_generation_failed_and_saves_nothing(monkeypatch, store):
    config = get_recommender_config()

    async def search_fails(*args, **kwargs):
        raise RuntimeError("search down")

    monkeypatch.setattr(engine, "generate", search_fails)
    with pytest.raises(PlanGenerationFailed):
        asyncio.run(service.generate_for_trip(None, "trip-1", road_trip_request(), FakePlacesClient(config), config))
    assert store.load_latest(None, "trip-1") is None
