"""Generation answers quickly: with includePlan it returns what GET /plan would, and with a deferred save it answers
before the plan is written while every read of the plan waits for the write."""

import asyncio
import threading
from typing import Any, Optional

import pytest

from recommendation_system.api import service
from recommendation_system.schemas import Day, Recommendation
from recommendation_system.storage.repository import Pool
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request


class MemoryStore:
    """In-memory stand-in for repository.py's generation writes and plan reads."""

    def __init__(self) -> None:
        self.saved: dict[str, dict[str, Any]] = {}

    def save_generation(self, db, trip_id, *, request, recommendations, days, metadata, generated_at) -> None:
        self.saved[trip_id] = {"recs": recommendations, "days": days,
                               "latest": {**metadata, "status": "complete", "generatedAt": generated_at}}

    def load_latest(self, db, trip_id) -> Optional[dict[str, Any]]:
        return self.saved.get(trip_id, {}).get("latest")

    def load_days(self, db, trip_id) -> list[Day]:
        return [d.model_copy(deep=True) for d in self.saved.get(trip_id, {}).get("days", [])]

    def load_recommendations(self, db, trip_id, status: Optional[str] = None) -> list[Recommendation]:
        recs = [r.model_copy(deep=True) for r in self.saved.get(trip_id, {}).get("recs", [])]
        return sorted((r for r in recs if status is None or r.status == status), key=lambda r: r.rank)

    def read_pool(self, db, trip_id) -> Pool:
        return Pool(trip_id, None, self.load_recommendations(db, trip_id))


@pytest.fixture
def store(monkeypatch) -> MemoryStore:
    memory = MemoryStore()
    for name in ("save_generation", "load_latest", "load_days", "load_recommendations", "read_pool"):
        monkeypatch.setattr(service.repo, name, getattr(memory, name))
    return memory


def test_the_plan_generate_returns_is_what_get_plan_returns(store, config):
    async def run():
        generated = await service.generate_for_trip(None, "trip-1", make_request(), FakePlacesClient(config), config,
                                                    include_plan=True)
        return generated, await service.get_plan_for_trip(None, "trip-1")

    generated, read = asyncio.run(run())
    assert generated.plan is not None and generated.plan.status == "complete"
    assert generated.plan.model_dump(mode="json") == read.model_dump(mode="json")
    # Every suggestion, not just the response's short list.
    assert len(generated.plan.suggestions) == generated.counts.suggested >= len(generated.suggestions)


def test_without_include_plan_there_is_no_plan(store, config):
    generated = asyncio.run(service.generate_for_trip(None, "trip-1", make_request(), FakePlacesClient(config), config))
    assert generated.plan is None


def test_a_deferred_save_answers_first_and_reads_wait_for_it(store, config, monkeypatch):
    released = threading.Event()
    save = store.save_generation

    def slow_save(*args: Any, **kwargs: Any) -> None:
        released.wait(5)
        save(*args, **kwargs)

    monkeypatch.setattr(service.repo, "save_generation", slow_save)

    async def run():
        generated = await service.generate_for_trip(None, "trip-2", make_request(), FakePlacesClient(config), config,
                                                    defer_save=True, include_plan=True)
        answered_before_saving = "trip-2" not in store.saved
        released.set()
        read = await service.get_plan_for_trip(None, "trip-2")  # waits for the save
        return generated, answered_before_saving, read

    generated, answered_before_saving, read = asyncio.run(run())
    assert answered_before_saving
    assert [d.date for d in read.days] == [d.date for d in generated.plan.days]
    assert "trip-2" not in service._pending_saves  # forgotten once saved


def test_a_regeneration_waits_for_the_previous_save(store, config, monkeypatch):
    released = threading.Event()
    save = store.save_generation
    order: list[str] = []

    def slow_save(db, trip_id, **kwargs: Any) -> None:
        released.wait(5)
        order.append(str(kwargs["days"][-1].date))
        save(db, trip_id, **kwargs)

    monkeypatch.setattr(service.repo, "save_generation", slow_save)

    async def run():
        await service.generate_for_trip(None, "trip-3", make_request(), FakePlacesClient(config), config,
                                        defer_save=True)
        second = asyncio.ensure_future(service.generate_for_trip(
            None, "trip-3", make_request(endDate="2026-11-03"), FakePlacesClient(config), config))
        await asyncio.sleep(0.05)
        released.set()
        return await second

    again = asyncio.run(run())
    assert order == ["2026-11-04", "2026-11-03"]  # saved in the order generated
    assert again.reused_search_pool  # re-planned from what the first one saved


def test_a_plan_read_stores_the_details_it_filled_in(store, config, monkeypatch):
    """Descriptions a read fills in are saved, so the next read doesn't look them up (and read every place) again."""
    asyncio.run(service.generate_for_trip(None, "trip-3", make_request(), FakePlacesClient(config), config))
    suggestion = next(r for r in store.saved["trip-3"]["recs"] if r.status == "suggested")
    suggestion.about = None

    async def fill(days: list[Day], recs: list[Recommendation], **_: Any) -> None:
        for rec in recs:
            rec.about = rec.about or f"About {rec.name}"

    stored: list[dict[str, dict[str, Any]]] = []
    monkeypatch.setattr(service, "_fill_details", fill)
    monkeypatch.setattr(service.repo, "save_place_details", lambda db, trip_id, found: stored.append(found) or 0)

    async def read() -> Any:
        plan = await service.get_plan_for_trip(None, "trip-3")
        await asyncio.gather(*service._late_stores)  # the background save
        return plan

    plan = asyncio.run(read())
    assert next(s for s in plan.suggestions if s.place_id == suggestion.place_id).about == f"About {suggestion.name}"
    assert len(stored) == 1 and stored[0][suggestion.place_id]["about"] == f"About {suggestion.name}"


def test_only_days_whose_visits_moved_are_written():
    from datetime import date

    def day(on: int, *visits: tuple[str, str]) -> Day:
        return Day.model_validate({"date": date(2026, 11, on), "dayIndex": on - 1, "kind": "explore", "stopName": "X",
                                   "activities": [{"placeId": pid, "name": pid, "category": "museum",
                                                   "startTime": start, "endTime": "23:00"} for pid, start in visits]})

    stored = [day(1, ("a", "09:00")), day(2, ("b", "10:00"))]
    edited = [day(1, ("a", "09:00")).model_copy(update={"weather": None}), day(2, ("b", "11:00"))]
    assert [d.date.day for d in service._changed_days(stored, edited)] == [2]
