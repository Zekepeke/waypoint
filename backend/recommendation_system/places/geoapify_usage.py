"""Geoapify credits spent today, so generation can stop starting new cities before the day's free credits run out.

Every Geoapify answer is counted here as the credits it costs (`credits_for`): a Places search 1 per 20 results, every
other call 1. The count is per UTC day and kept in Firestore (geoapifyUsage/{YYYY-MM-DD}.credits), so a redeploy or a
container that scaled to zero picks up where the day was. Writes are batched: what this process spent is added to the
day's document at most every FLUSH_S seconds (and on shutdown), and the stored total is read again every RELOAD_S, so
other processes (a `modal serve` beside the deployed app, a seeding script) are counted too.

Without a store attached (tests, scripts) it only counts in memory.
"""

from __future__ import annotations

import asyncio
import logging
import math
import threading
import time
from datetime import datetime, timezone
from typing import Any, Callable, Optional

logger = logging.getLogger(__name__)

COLLECTION = "geoapifyUsage"
FLUSH_S = 5.0
RELOAD_S = 600.0
PLACES_RESULTS_PER_CREDIT = 20

ReadDay = Callable[[str], int]
AddToDay = Callable[[str, int], None]


def credits_for(path: str, body: Optional[dict[str, Any]]) -> int:
    """What one successful Geoapify answer costs: Places searches 1 credit per 20 results (at least 1), every other
    API (geocoding, place details, routing) 1 per call."""
    if path.startswith("/v2/places"):
        results = len((body or {}).get("features") or [])
        return max(1, math.ceil(results / PLACES_RESULTS_PER_CREDIT))
    return 1


def today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


class GeoapifyUsage:
    """The day's credits: what the store says plus what this process spent since. Thread-safe."""

    def __init__(self, *, flush_s: float = FLUSH_S, reload_s: float = RELOAD_S,
                 day: Callable[[], str] = today) -> None:
        self._flush_s, self._reload_s, self._day = flush_s, reload_s, day
        self._read: Optional[ReadDay] = None
        self._add: Optional[AddToDay] = None
        self._state = threading.Lock()  # the counters below
        self._io = threading.Lock()  # one store read or write at a time, so a reload never misses a flush
        self._stored: dict[str, int] = {}  # each day's total as last read from (or written to) the store
        self._pending: dict[str, int] = {}  # spent here, not written yet
        self._writing: dict[str, int] = {}  # being written now: still counted
        self._loaded: dict[str, float] = {}  # when each day was last read from the store (monotonic)
        self._flush_task: Optional[asyncio.Task[None]] = None

    @property
    def attached(self) -> bool:
        return self._read is not None

    def attach(self, read: ReadDay, add: AddToDay) -> None:
        """Keep the count in a store (see firestore_store). Idempotent: the first store attached stays."""
        if self._read is None:
            self._read, self._add = read, add

    def record(self, credits: int) -> None:
        """Count credits just spent. Written to the store within FLUSH_S when one is attached."""
        if credits <= 0:
            return
        day = self._day()
        with self._state:
            self._pending[day] = self._pending.get(day, 0) + credits
        self._schedule_flush()

    def spent_today(self) -> int:
        """What is known now, without asking the store."""
        day = self._day()
        with self._state:
            return self._stored.get(day, 0) + self._writing.get(day, 0) + self._pending.get(day, 0)

    async def credits_today(self) -> int:
        """The day's credits, read from the store first when it hasn't been for RELOAD_S."""
        day = self._day()
        loaded = self._loaded.get(day)
        if self._read is not None and (loaded is None or time.monotonic() - loaded >= self._reload_s):
            try:
                await asyncio.to_thread(self._reload, day)
            except Exception as exc:  # the store is down: what this process knows still counts
                logger.warning("Reading today's Geoapify credits failed: %r", exc)
                self._loaded[day] = time.monotonic() - self._reload_s + 60  # try again in a minute
        return self.spent_today()

    async def over_budget(self, budget: int) -> bool:
        """True once the day's credits reach `budget`. A budget of 0 or less never is."""
        return budget > 0 and await self.credits_today() >= budget

    def _reload(self, day: str) -> None:
        assert self._read is not None
        with self._io:
            value = int(self._read(day))
            with self._state:
                self._stored[day] = value
            self._loaded[day] = time.monotonic()

    def flush(self) -> None:
        """Write what was spent here to the store (blocking). Whatever fails to write is kept for the next try."""
        if self._add is None:
            return
        with self._io:
            with self._state:
                batch, self._pending = self._pending, {}
                for day, n in batch.items():
                    self._writing[day] = self._writing.get(day, 0) + n
            for day, n in batch.items():
                try:
                    self._add(day, n)
                except Exception as exc:
                    logger.warning("Saving %d Geoapify credits for %s failed: %r", n, day, exc)
                    with self._state:
                        self._writing[day] -= n
                        self._pending[day] = self._pending.get(day, 0) + n
                    continue
                with self._state:
                    self._writing[day] -= n
                    self._stored[day] = self._stored.get(day, 0) + n

    async def aflush(self) -> None:
        """flush, off the event loop (the app's shutdown)."""
        if self._add is not None and self._pending:
            await asyncio.to_thread(self.flush)

    def _schedule_flush(self) -> None:
        if self._add is None or (self._flush_task is not None and not self._flush_task.done()):
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:  # called outside the event loop: the next scheduled flush (or shutdown) writes it
            return

        async def later() -> None:
            await asyncio.sleep(self._flush_s)
            try:
                await asyncio.to_thread(self.flush)
            except Exception as exc:
                logger.warning("Saving Geoapify credits failed: %r", exc)

        self._flush_task = loop.create_task(later())

    def reset(self) -> None:
        """Tests: forget everything, and detach the store."""
        with self._state:
            self._stored.clear()
            self._pending.clear()
            self._writing.clear()
            self._loaded.clear()
        self._read = self._add = None
        if self._flush_task is not None and not self._flush_task.done():
            self._flush_task.cancel()
        self._flush_task = None


def firestore_store(get_db: Callable[[], Any]) -> tuple[ReadDay, AddToDay]:
    """(read, add) over geoapifyUsage/{day}: one document per day, added to with Firestore's Increment."""
    from google.cloud import firestore

    def read(day: str) -> int:
        snap = get_db().collection(COLLECTION).document(day).get()
        return int((snap.to_dict() or {}).get("credits") or 0) if snap.exists else 0

    def add(day: str, credits: int) -> None:
        get_db().collection(COLLECTION).document(day).set(
            {"credits": firestore.Increment(credits), "updatedAt": firestore.SERVER_TIMESTAMP}, merge=True)

    return read, add


# The process's count, shared by every Geoapify client (its plan's limit is per key, not per request).
usage = GeoapifyUsage()
