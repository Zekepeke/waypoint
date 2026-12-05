"""Events near a trip day (Story 10): where the traveler is that day, Ticketmaster's events around it, and a cache.

Where: a stay day is centered on its stop; a travel day on where it ends (the night's town, else where the next day
starts; the way-home day on where the trip was the day before).

The search is cached in Firestore (eventSearches/{key}, keyed by the rounded point, the date and the radius) for
CACHE_HOURS, so members opening the same day don't each spend a request. When Ticketmaster fails, the list is empty
with a reason and the page says events aren't available: it never breaks the trip page.

Without a key, production (APP_ENV=production) shows the sample events in fixtures/ticketmaster_sample.json as source
"sample", which the page labels "Sample events", so a deployment without Ticketmaster still shows what the feature does.
Development shows none ("not configured"), unless EVENTS_FIXTURE=1 serves the same file as source "fixture", unlabeled,
to work on the page as if it were live (ignored in production). Either way the events are moved to the day and place
being viewed, go through the same normalizer, and are never cached."""

from __future__ import annotations

import copy
import json
import logging
import math
from datetime import date, datetime, timedelta, timezone
from functools import lru_cache
from pathlib import Path
from typing import Any, Optional

import httpx
from google.cloud.firestore import Client as FirestoreClient

from app.config import Settings
from app.schemas.events import EventOut, EventsResponse
from app.services.events import ticketmaster
from recommendation_system.domain import LatLng
from recommendation_system.schemas import Day
from recommendation_system.storage import repository as plan_repo

logger = logging.getLogger(__name__)

CACHE = "eventSearches"
CACHE_HOURS = 6
FIXTURE_PATH = Path(__file__).resolve().parents[3] / "fixtures" / "ticketmaster_sample.json"


def fixture_enabled(settings: Settings) -> bool:
    """Fixture events: only asked for, only without a real key, and never in production."""
    if not settings.events_fixture or settings.ticketmaster_api_key:
        return False
    if settings.is_production:
        logger.error("EVENTS_FIXTURE is set in production: ignored (production shows labeled sample events instead)")
        return False
    return True


def _point(day: Optional[Day], last: bool) -> Optional[LatLng]:
    if day is None:
        return None
    if last and day.overnight_location is not None:
        return LatLng(day.overnight_location.lat, day.overnight_location.lng)
    located = [a.location for a in day.activities if a.location is not None]
    if not located:
        return None
    where = located[-1] if last else located[0]
    return LatLng(where.lat, where.lng)


def day_location(db: FirestoreClient, trip_id: str, when: date) -> Optional[LatLng]:
    """Where the traveler is on `when` (see the module docstring), or None when the plan doesn't say."""
    days = {d.date: d for d in plan_repo.load_days(db, trip_id)}
    latest = plan_repo.load_latest(db, trip_id) or {}
    stops = latest.get("stops") or []

    def stop_at(index: Optional[int]) -> Optional[LatLng]:
        if index is None or not 0 <= index < len(stops):
            return None
        where = stops[index].get("location") or {}
        return LatLng(where["lat"], where["lng"]) if "lat" in where and "lng" in where else None

    day = days.get(when)
    if day is None:
        return stop_at(0)
    if day.kind == "explore":
        return stop_at(day.stop_index) or _point(day, last=False)
    before, after = days.get(when - timedelta(days=1)), days.get(when + timedelta(days=1))
    if day.overnight_location is not None:
        return _point(day, last=True)
    if day.kind == "departure":
        return _point(before, last=True) or stop_at(day.stop_index)
    return _point(after, last=False) or _point(day, last=True) or stop_at(day.stop_index)


@lru_cache(maxsize=1)
def _fixture() -> dict[str, Any]:
    return json.loads(FIXTURE_PATH.read_text())


def fixture_body(when: date, near: LatLng) -> dict[str, Any]:
    """The sample response with every event on `when` and its venue moved to within a few km of `near`."""
    body = copy.deepcopy(_fixture())
    for i, event in enumerate((body.get("_embedded") or {}).get("events") or []):
        start = (event.get("dates") or {}).get("start") or {}
        start["localDate"] = when.isoformat()
        start.pop("dateTime", None)  # its UTC instant would belong to the original date
        km, bearing = 0.8 + 0.6 * i, math.radians(60 * i)
        lat = near.lat + km * math.cos(bearing) / 111.0
        lng = near.lng + km * math.sin(bearing) / (111.0 * max(0.1, math.cos(math.radians(near.lat))))
        for venue in (event.get("_embedded") or {}).get("venues") or []:
            venue["location"] = {"latitude": f"{lat:.5f}", "longitude": f"{lng:.5f}"}
    return body


def cache_key(near: LatLng, when: date) -> str:
    return f"{near.lat:.2f}_{near.lng:.2f}_{when.isoformat()}_{ticketmaster.RADIUS_MILES}mi"


def _cached(db: FirestoreClient, key: str, now: datetime) -> Optional[list[EventOut]]:
    try:
        snap = db.collection(CACHE).document(key).get()
    except Exception as exc:  # the cache only saves requests
        logger.warning("Reading cached events %s failed: %r", key, exc)
        return None
    data = snap.to_dict() if snap.exists else None
    fetched = (data or {}).get("fetchedAt")
    if not data or not isinstance(fetched, datetime) or now - fetched > timedelta(hours=CACHE_HOURS):
        return None
    return [EventOut.model_validate(e) for e in data.get("events") or []]


def _store(db: FirestoreClient, key: str, near: LatLng, when: date, events: list[EventOut], now: datetime) -> None:
    try:
        db.collection(CACHE).document(key).set({
            "events": [e.model_dump(by_alias=True, mode="json") for e in events], "fetchedAt": now,
            "date": when.isoformat(), "lat": near.lat, "lng": near.lng, "radiusMiles": ticketmaster.RADIUS_MILES,
        })
    except Exception as exc:
        logger.warning("Caching events %s failed: %r", key, exc)


async def events_for_day(
    db: FirestoreClient, trip_id: str, when: date, *, settings: Settings, http: httpx.AsyncClient,
    near: Optional[LatLng] = None, now: Optional[datetime] = None,
) -> EventsResponse:
    """The events near the trip on `when`. Never raises for the provider's sake: the list is empty, with a reason."""
    from starlette.concurrency import run_in_threadpool

    now = now or datetime.now(timezone.utc)
    near = near or await run_in_threadpool(day_location, db, trip_id, when)
    if near is None:
        return EventsResponse(date=when, available=False, reason="no_location")
    if not settings.ticketmaster_api_key:
        if fixture_enabled(settings):
            return EventsResponse(date=when, events=ticketmaster.normalize(fixture_body(when, near), when),
                                  source="fixture")
        if settings.is_production:
            return EventsResponse(date=when, events=ticketmaster.normalize(fixture_body(when, near), when),
                                  source="sample")
        return EventsResponse(date=when, available=False, reason="not_configured")

    key = cache_key(near, when)
    cached = await run_in_threadpool(_cached, db, key, now)
    if cached is not None:
        return EventsResponse(date=when, events=cached, source="cache")
    try:
        body = await ticketmaster.search(http, settings.ticketmaster_api_key, near.lat, near.lng, when)
    except ticketmaster.TicketmasterError as exc:
        logger.warning("Ticketmaster events for trip %s on %s failed: %s", trip_id, when, exc)
        return EventsResponse(date=when, available=False, reason="provider_error")
    events = ticketmaster.normalize(body, when)
    await run_in_threadpool(_store, db, key, near, when, events, now)
    return EventsResponse(date=when, events=events)
