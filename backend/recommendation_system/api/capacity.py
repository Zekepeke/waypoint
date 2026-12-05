"""Past the day's Geoapify budget, new cities wait until tomorrow; cities searched recently can still be planned.

A fresh search of a new city costs ~60-100 Geoapify credits; planning a city whose searches are stored
(places/stored_searches.py) costs close to none. So once the day's credits (places/geoapify_usage.py) reach
GEOAPIFY_DAILY_BUDGET, a generation that would search afresh goes ahead only for a destination trip whose every stop is
a cached city, and otherwise is refused up front with the cities that are (AtCapacity, 503 AT_CAPACITY): never a
plan that fails halfway because the credits ran out. A re-plan from the trip's own stored search spends nothing and is
never held back.

A cached city is a stop of a destination trip planned from a fresh search, kept in cachedCities/{placeId} for as long
as its searches are kept.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient
from starlette.concurrency import run_in_threadpool

from app.errors import AtCapacity
from recommendation_system.domain import ResolvedStop
from recommendation_system.places.geoapify_usage import usage as geoapify_usage
from recommendation_system.places.stored_searches import DEFAULT_TTL_S
from recommendation_system.schemas import GenerateRequest

logger = logging.getLogger(__name__)

CITIES = "cachedCities"
SUGGESTED = 6  # cities named in the message
_LOOKED_AT = 50  # most recent cached cities read to pick them from

_writing: set["asyncio.Task[None]"] = set()


def _doc_id(place_id: str) -> str:
    return hashlib.sha1(place_id.encode("utf-8")).hexdigest()  # a place id may hold "/" (OSM ids do not, others may)


def cached_cities(db: FirestoreClient, now: Optional[datetime] = None) -> list[dict[str, Any]]:
    """The cities planned from a fresh search within the stored searches' lifetime, most recent first:
    [{"placeId", "name", "cachedAt"}]. Empty when the read fails."""
    now = now or datetime.now(timezone.utc)
    since = now - timedelta(seconds=DEFAULT_TTL_S)
    try:
        from google.cloud.firestore_v1.base_query import FieldFilter

        query = (db.collection(CITIES).where(filter=FieldFilter("cachedAt", ">=", since))
                 .order_by("cachedAt", direction="DESCENDING").limit(_LOOKED_AT))
        return [snap.to_dict() or {} for snap in query.stream()]
    except Exception as exc:
        logger.warning("Reading the cached cities failed: %r", exc)
        return []


def capacity_message(cities: list[dict[str, Any]]) -> str:
    names = list(dict.fromkeys(str(c.get("name") or "").strip() for c in cities if c.get("name")))[:SUGGESTED]
    if not names:
        return "We're at capacity for new cities today. Please try again tomorrow."
    return f"We're at capacity for new cities today. Try one of these: {', '.join(names)}."


async def check(db: FirestoreClient, request: GenerateRequest, daily_budget: int) -> None:
    """Raise AtCapacity if the day's Geoapify credits have reached the budget and this trip would search a city that
    isn't cached. Call it only for a fresh search (not a re-plan from the trip's stored one)."""
    if not await geoapify_usage.over_budget(daily_budget):
        return
    cities = await run_in_threadpool(cached_cities, db)
    known = {c.get("placeId") for c in cities}
    if request.trip_type == "destination" and request.stops and all(s.place_id in known for s in request.stops):
        return
    logger.warning("Geoapify budget reached (%d credits): refused a new %s to %s", daily_budget, request.trip_type,
                   ", ".join(s.name for s in request.stops))
    raise AtCapacity(capacity_message(cities))


def _remember(db: FirestoreClient, stops: list[ResolvedStop], now: datetime) -> None:
    batch = db.batch()
    for stop in stops:
        if stop.place_id:
            batch.set(db.collection(CITIES).document(_doc_id(stop.place_id)),
                      {"placeId": stop.place_id, "name": stop.name, "countryCode": stop.country_code,
                       "cachedAt": now})
    batch.commit()


def remember(db: FirestoreClient, request: GenerateRequest, stops: list[ResolvedStop],
             now: Optional[datetime] = None) -> None:
    """After a destination trip was planned from a fresh search: its stops are cached cities now. In the background,
    and never fatal (the list only steers what is suggested past the budget)."""
    if request.trip_type != "destination" or not stops:
        return
    now = now or datetime.now(timezone.utc)

    async def write() -> None:
        try:
            await run_in_threadpool(_remember, db, stops, now)
        except Exception as exc:
            logger.warning("Remembering cached cities failed: %r", exc)

    task = asyncio.get_running_loop().create_task(write())
    _writing.add(task)
    task.add_done_callback(_writing.discard)
