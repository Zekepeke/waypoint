"""The generated Barcelona trip Story 12's evals and tests use: planned by the real engine from the fake places client
(no network, the same every run), Mon 2026-11-02 to Fri 2026-11-06, landing Monday at 13:00 (so Monday is planned
from 14:30) and flying home Friday (a departure day, nothing planned). Events come from the development fixture."""

from __future__ import annotations

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Any

from app.config import get_settings
from app.schemas.events import EventsResponse
from app.schemas.trips import TripOut
from app.services.events import service as events_service
from recommendation_system import engine
from recommendation_system.api import service as plan_service
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.schemas.request import FlightTimes
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.integration.test_one_day import REQUEST
from trip_assistant.tests.helpers import make_trip
from trip_assistant.tools.registry import EventLookup

LANDING = REQUEST.model_copy(update={"flight_times": FlightTimes.model_validate({"arriveAt": "2026-11-02T13:00:00"})})
CENTER = LatLng(41.3874, 2.1686)


@lru_cache(maxsize=1)
def generated() -> engine.GenerationResult:
    """Planned once, on a thread of its own so it works whether or not an event loop is running (tests, evals)."""
    config = get_recommender_config()

    def plan() -> engine.GenerationResult:
        return asyncio.run(engine.generate(LANDING, FakePlacesClient(config), config,
                                           now=datetime(2026, 10, 1, tzinfo=timezone.utc)))

    with ThreadPoolExecutor(max_workers=1) as pool:
        return pool.submit(plan).result()


def latest() -> dict[str, Any]:
    stored = plan_service._metadata(generated(), "fingerprint", get_recommender_config(), False, [])
    return {**stored, "status": "complete", "generatedAt": datetime(2026, 10, 1, tzinfo=timezone.utc),
            "request": LANDING.model_dump(by_alias=True, mode="json")}


def trip(**update: Any) -> TripOut:
    return make_trip().model_copy(update={"version": 3, "start_date": LANDING.start_date, "end_date": LANDING.end_date,
                                          "pinned_items": [], **update})


def fixture_events() -> EventLookup:
    """Story 10's events for a day, from the development fixture (no Ticketmaster key, EVENTS_FIXTURE on)."""
    settings = get_settings().model_copy(update={"ticketmaster_api_key": "", "events_fixture": True})

    async def lookup(when: date) -> EventsResponse:
        return await events_service.events_for_day(None, "eval", when, settings=settings, http=None,  # type: ignore[arg-type]
                                                   near=CENTER)

    return lookup
