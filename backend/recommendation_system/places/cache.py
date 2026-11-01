"""Process-wide memory of recent place and landmark searches, shared by every request.

A city's places barely change in a day, so a second trip to Rome (or a re-plan with new preferences) reuses
the searches the first one made instead of spending Geoapify credits and time again. OSM data is ODbL and
Wikipedia is CC BY-SA, so keeping results is allowed.

In memory, per process: on several backend instances each keeps its own. Move it to a shared store
(Firestore, Redis) if the backend scales out.
"""

from __future__ import annotations

import time
from collections import OrderedDict
from typing import Generic, Hashable, Optional, TypeVar

V = TypeVar("V")


class TTLCache(Generic[V]):
    """At most max_items entries, each kept for ttl_s seconds; the least recently used go first."""

    def __init__(self, ttl_s: float, max_items: int) -> None:
        self.ttl_s = ttl_s
        self.max_items = max_items
        self._items: OrderedDict[Hashable, tuple[float, V]] = OrderedDict()

    def get(self, key: Hashable) -> Optional[V]:
        hit = self._items.get(key)
        if hit is None:
            return None
        if time.monotonic() - hit[0] >= self.ttl_s:
            del self._items[key]
            return None
        self._items.move_to_end(key)
        return hit[1]

    def put(self, key: Hashable, value: V) -> None:
        self._items[key] = (time.monotonic(), value)
        self._items.move_to_end(key)
        while len(self._items) > self.max_items:
            self._items.popitem(last=False)

    def forget(self, key: Hashable) -> None:
        self._items.pop(key, None)

    def clear(self) -> None:
        self._items.clear()


def point_key(lat: float, lng: float) -> tuple[float, float]:
    """Coordinates rounded to ~10 m, so the same search from the same stop hits the cache."""
    return round(lat, 4), round(lng, 4)
