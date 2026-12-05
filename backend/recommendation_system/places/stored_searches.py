"""Place searches kept in Firestore, so a city searched once costs (almost) no Geoapify credits again for a week,
across restarts and redeploys: the shared layer under the process's memory cache (places/opendata.py).

The same write-through pattern as the events (eventSearches) and weather normals (weatherNormals) caches: read on a
memory miss, written after a live search, `fetchedAt` checked against the TTL on read, and never fatal (a failed read
or write only costs the live search). One document per search (placeSearches/{sha1 of its key}), holding the parsed
places as gzipped JSON (a bubble's ~160 places are ~30-60 KB; Firestore holds 1 MiB). `expireAt` lets a Firestore TTL
policy on the collection delete old documents (optional: an expired one is ignored either way).

A bubble's category search also records its `spot` (the circle and result cap, without the categories): past the
day's Geoapify budget, a search for a spot already searched with other categories is answered from that search, the
places of the requested types only (`any_at`), instead of spending credits on a city that is already known.

OSM data is ODbL and Wikipedia's is CC BY-SA: keeping it is allowed.
"""

from __future__ import annotations

import dataclasses
import gzip
import hashlib
import json
import logging
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Hashable, Optional

from recommendation_system.domain import LatLng, Place, ResolvedStop

logger = logging.getLogger(__name__)

COLLECTION = "placeSearches"
DEFAULT_TTL_S = 7 * 24 * 3600
ANY_AT_CANDIDATES = 5


def doc_id(key: Hashable) -> str:
    """A stable id for a cache key (a tuple of strings, numbers and tuples, whose repr is the same in every process)."""
    return hashlib.sha1(repr(key).encode("utf-8")).hexdigest()


# --- Places and stops as JSON ---

def place_to_dict(place: Place) -> dict[str, Any]:
    return dataclasses.asdict(place)


def place_from_dict(data: dict[str, Any]) -> Place:
    known = {f.name for f in dataclasses.fields(Place)}
    values = {k: v for k, v in data.items() if k in known}
    values["location"] = LatLng(**values["location"])
    for name in ("types", "includes"):
        if name in values:
            values[name] = tuple(values[name])
    return Place(**values)


def _corners(value: Any) -> Optional[tuple[LatLng, LatLng]]:
    return (LatLng(**value[0]), LatLng(**value[1])) if value else None


def stop_to_dict(stop: ResolvedStop) -> dict[str, Any]:
    return dataclasses.asdict(stop)


def stop_from_dict(data: dict[str, Any]) -> ResolvedStop:
    known = {f.name for f in dataclasses.fields(ResolvedStop)}
    values = {k: v for k, v in data.items() if k in known}
    values["location"] = LatLng(**values["location"])
    values["viewport"] = _corners(values.get("viewport"))
    values["area_bounds"] = _corners(values.get("area_bounds"))
    return ResolvedStop(**values)


def _pack(items: list[dict[str, Any]]) -> bytes:
    return gzip.compress(json.dumps(items, separators=(",", ":"), ensure_ascii=False).encode("utf-8"))


def _unpack(payload: Any) -> list[dict[str, Any]]:
    return list(json.loads(gzip.decompress(bytes(payload)).decode("utf-8")))


class StoredSearches:
    """Blocking reads and writes (callers run them in a thread)."""

    def __init__(self, get_db: Callable[[], Any], ttl_s: float = DEFAULT_TTL_S,
                 now: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._get_db, self._ttl, self._now = get_db, timedelta(seconds=ttl_s), now

    def _fresh(self, data: Optional[dict[str, Any]]) -> bool:
        fetched = (data or {}).get("fetchedAt")
        return isinstance(fetched, datetime) and self._now() - fetched < self._ttl

    def get(self, key: Hashable) -> Optional[list[dict[str, Any]]]:
        """The items stored for this search, or None (never searched, expired, or the read failed)."""
        try:
            snap = self._get_db().collection(COLLECTION).document(doc_id(key)).get()
            data = snap.to_dict() if snap.exists else None
            if not data or not self._fresh(data):
                return None
            return _unpack(data["payload"])
        except Exception as exc:  # the cache only saves credits
            logger.warning("Reading a stored place search failed: %r", exc)
            return None

    def put(self, key: Hashable, kind: str, items: list[dict[str, Any]], *, spot: Optional[str] = None,
            types: Optional[list[str]] = None) -> None:
        now = self._now()
        doc: dict[str, Any] = {"kind": kind, "payload": _pack(items), "count": len(items), "fetchedAt": now,
                               "expireAt": now + self._ttl}
        if spot is not None:
            doc["spot"], doc["types"] = spot, list(types or [])
        try:
            self._get_db().collection(COLLECTION).document(doc_id(key)).set(doc)
        except Exception as exc:
            logger.warning("Storing a place search failed: %r", exc)

    def any_at(self, spot: str, wanted_types: list[str]) -> Optional[list[dict[str, Any]]]:
        """The places of `wanted_types` from a stored search of this spot made for other types: the one that asked
        for the most of the wanted types. None when the spot was never searched (or the read failed)."""
        from google.cloud.firestore_v1.base_query import FieldFilter

        try:
            found = list(self._get_db().collection(COLLECTION).where(filter=FieldFilter("spot", "==", spot))
                         .limit(ANY_AT_CANDIDATES).stream())
        except Exception as exc:
            logger.warning("Looking up stored searches of a spot failed: %r", exc)
            return None
        wanted = set(wanted_types)
        best = max((d.to_dict() or {} for d in found if self._fresh(d.to_dict())),
                   key=lambda d: len(wanted & set(d.get("types") or [])), default=None)
        if best is None:
            return None
        try:
            items = _unpack(best["payload"])
        except Exception as exc:
            logger.warning("A stored place search is unreadable: %r", exc)
            return None
        return [i for i in items if i.get("primary_type") in wanted or wanted & set(i.get("types") or [])]
