"""Keeping within a place service's free plan, and off a service that isn't answering.

Pacer spaces a service's requests so they stay under its requests-per-second limit (Geoapify's free plan allows 5,
TomTom's a few): a plan's searches all start at once, and a burst past the limit is slowed or refused, which costs
results (and credits, for the ones refused after they're counted). Breaker stops asking a service that keeps failing
to connect (a network problem, an outage): after FAILURES in a row it fails fast for COOL_DOWN_S, so a trip's
remaining searches don't each wait out a timeout, then lets requests through again. Both per process (asyncio:
a slot is reserved without awaiting).
"""

from __future__ import annotations

import asyncio
import logging
import time

logger = logging.getLogger(__name__)


class Pacer:
    """Spaces requests 1 / per_second apart across the process."""

    def __init__(self, per_second: float) -> None:
        self.per_second = per_second
        self._next = 0.0

    def delay(self) -> float:
        """Reserve the next slot, and say how long to wait for it."""
        now = time.monotonic()
        slot = max(now, self._next)
        self._next = slot + 1.0 / self.per_second
        return slot - now

    async def wait(self) -> None:
        delay = self.delay()
        if delay > 0:
            await asyncio.sleep(delay)

    def reset(self) -> None:
        self._next = 0.0


class Breaker:
    """Fails fast for a while after a service fails to connect `failures` times in a row."""

    FAILURES = 4
    COOL_DOWN_S = 30.0

    def __init__(self, name: str, failures: int = FAILURES, cool_down_s: float = COOL_DOWN_S) -> None:
        self.name = name
        self.failures = failures
        self.cool_down_s = cool_down_s
        self._count = 0
        self._until = 0.0

    def is_open(self) -> bool:
        """True while requests to the service are being skipped."""
        return time.monotonic() < self._until

    def failed(self) -> None:
        self._count += 1
        if self._count >= self.failures and not self.is_open():
            self._until = time.monotonic() + self.cool_down_s
            self._count = 0
            logger.warning("%s isn't connecting: skipping it for %.0fs", self.name, self.cool_down_s)

    def succeeded(self) -> None:
        self._count = 0

    def reset(self) -> None:
        self._count = 0
        self._until = 0.0
