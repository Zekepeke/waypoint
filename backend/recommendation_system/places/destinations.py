"""A stored list of the places worth a trip of their own, worldwide, so suggestions, a round trip's way home and the
cities a road trip adds on the way need no live search.

The scan that finds them (places/destination_scan.py: a few worldwide Wikidata queries and the English Wikivoyage
guides' lengths) is run once, by scripts/refresh_destinations.py, and its answer kept: compressed in Firestore
(datasets/destinations, split into parts under Firestore's document size limit) and a copy in the repository
(data/destinations.json.gz) to fall back on. Reading it costs a few Firestore reads per process per day
(`DestinationStore`), and a lookup is a distance filter in memory.

Each place carries how it was rated (places/destination_rules.py): its tier, score, reason and how far it reaches.
The list covers the land around every place in it (`cells`, whole degrees); a search centered elsewhere (out at sea,
or with no list at all) falls back to the live query.
"""

from __future__ import annotations

import asyncio
import copy
import gzip
import json
import logging
import math
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional

from recommendation_system.domain import LatLng, Place
from recommendation_system.geo import haversine_km
from recommendation_system.places.parsing import place_id

logger = logging.getLogger(__name__)

FORMAT = 2
COLLECTION, DOCUMENT = "datasets", "destinations"
PART_DOCUMENT = "destinations_part_{}"
PART_BYTES = 900_000  # Firestore keeps at most 1 MiB in a document
BUNDLED = Path(__file__).resolve().parent.parent / "data" / "destinations.json.gz"
# A whole-degree cell is covered when a place in the list is within this many cells of it: the land around the
# places, not the empty ocean between continents.
COVER_MARGIN_CELLS = 2


def cell_of(point: LatLng) -> tuple[int, int]:
    return math.floor(point.lat), (math.floor(point.lng) + 180) % 360 - 180


def covered_cells(places: Iterable[Place], margin: int = COVER_MARGIN_CELLS) -> frozenset[tuple[int, int]]:
    cells: set[tuple[int, int]] = set()
    for lat, lng in {cell_of(p.location) for p in places}:
        for i in range(lat - margin, lat + margin + 1):
            for j in range(lng - margin, lng + margin + 1):
                cells.add((i, (j + 180) % 360 - 180))
    return frozenset(cells)


@dataclass
class DestinationDataset:
    built_at: str
    places: list[Place]
    cells: frozenset[tuple[int, int]] = frozenset()

    def __post_init__(self) -> None:
        if not self.cells:
            self.cells = covered_cells(self.places)

    def covers(self, center: LatLng) -> bool:
        return cell_of(center) in self.cells

    def near(self, center: LatLng, radius_km: float) -> list[Place]:
        """The places within radius_km of the center, best first (copies: callers may keep them)."""
        found = [p for p in self.places if haversine_km(center, p.location) <= radius_km]
        return [copy.copy(p) for p in sorted(found, key=lambda p: (-(p.worth_score or 0), -p.notability))]

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT, "builtAt": self.built_at,
            # [wikidata id, name, lat, lng, kind, editions, population, description, country, tier, score, extent km,
            #  reason]: short, as it is stored whole
            "places": [[p.wikidata, p.name, round(p.location.lat, 4), round(p.location.lng, 4), p.primary_type,
                        p.notability, p.population, p.summary, p.country_code, p.tier, p.worth_score, p.extent_km,
                        p.worth_reason] for p in self.places],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DestinationDataset":
        if data.get("format") != FORMAT:
            raise ValueError(f"destination list format {data.get('format')!r} is not {FORMAT}")
        places = [Place(id=place_id(qid, None, None, f"wd{qid}"), name=name, location=LatLng(lat, lng), types=(kind,),
                        primary_type=kind, summary=description, wikidata=qid, notability=links, population=pop,
                        country_code=country, tier=tier, worth_score=score, extent_km=extent, worth_reason=reason)
                  for qid, name, lat, lng, kind, links, pop, description, country, tier, score, extent, reason
                  in data["places"]]
        return cls(str(data.get("builtAt", "")), places)

    def to_bytes(self) -> bytes:
        """gzip of the compact JSON: what is stored (in parts in Firestore, whole in the repository)."""
        return gzip.compress(json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

    @classmethod
    def from_bytes(cls, payload: bytes) -> "DestinationDataset":
        return cls.from_dict(json.loads(gzip.decompress(payload).decode("utf-8")))

    def to_firestore(self) -> tuple[dict[str, Any], list[dict[str, Any]]]:
        """(the index document, the part documents): the compressed list cut into parts Firestore can hold, put back
        together in order by `join_stored`."""
        payload = self.to_bytes()
        parts = [{"index": i, "payload": payload[start:start + PART_BYTES]}
                 for i, start in enumerate(range(0, len(payload), PART_BYTES))]
        index = {"format": FORMAT, "builtAt": self.built_at, "count": len(self.places), "parts": len(parts)}
        return index, parts


def join_stored(index: Optional[dict[str, Any]], read_part: Callable[[int], Optional[dict[str, Any]]],
                ) -> Optional[dict[str, Any]]:
    """The stored list as one document ({"payload": bytes}), from its index document and its parts; None when there
    is no index, or a part is missing (a half-written list is no list)."""
    if not index or index.get("format") != FORMAT or not index.get("parts"):
        return None
    chunks: list[bytes] = []
    for i in range(int(index["parts"])):
        part = read_part(i)
        if not part or "payload" not in part:
            logger.warning("Part %d of the stored destination list is missing", i)
            return None
        chunks.append(bytes(part["payload"]))
    return {"payload": b"".join(chunks)}


def read_bundled(path: Path = BUNDLED) -> Optional[DestinationDataset]:
    try:
        raw = path.read_bytes()
        return DestinationDataset.from_bytes(raw) if path.suffix == ".gz" else \
            DestinationDataset.from_dict(json.loads(raw.decode("utf-8")))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("The bundled destination list %s is unreadable: %r", path, exc)
        return None


def decode_stored(document: Optional[dict[str, Any]]) -> Optional[DestinationDataset]:
    """The dataset in a stored document's data ({"payload": gzip bytes}), or None (none, or not one we can read)."""
    payload = (document or {}).get("payload")
    if not payload:
        return None
    try:
        return DestinationDataset.from_bytes(bytes(payload))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("The stored destination list is unreadable: %r", exc)
        return None


class DestinationStore:
    """The list for this process: read from Firestore at most once per `ttl_s` (a failed read is tried again after
    `retry_s`), else from the bundled copy. Everyone asking at once shares one load."""

    def __init__(
        self, read_stored: Optional[Callable[[], Optional[dict[str, Any]]]] = None, ttl_s: float = 86_400,
        retry_s: float = 300, bundled: Path = BUNDLED,
    ) -> None:
        self._read_stored = read_stored
        self._ttl_s, self._retry_s, self._bundled = ttl_s, retry_s, bundled
        self._data: Optional[DestinationDataset] = None
        self._valid_until = 0.0
        self._lock = asyncio.Lock()
        self.stored_reads = 0  # loads from Firestore: how often it is asked is what this exists to keep low

    async def get(self) -> Optional[DestinationDataset]:
        if time.monotonic() < self._valid_until:
            return self._data
        async with self._lock:
            if time.monotonic() < self._valid_until:
                return self._data
            data, failed = None, False
            if self._read_stored is not None:
                self.stored_reads += 1
                try:
                    data = decode_stored(await asyncio.to_thread(self._read_stored))
                except Exception as exc:  # Firestore down: the bundled copy serves, and we ask again soon
                    logger.warning("Reading the stored destination list failed: %r", exc)
                    failed = True
            if data is None:
                data = await asyncio.to_thread(read_bundled, self._bundled)
            self._data = data
            self._valid_until = time.monotonic() + (self._retry_s if failed else self._ttl_s)
            return data


_bundled_only: Optional[DestinationStore] = None


def bundled_store() -> DestinationStore:
    """The store for clients with no database: the copy in the repository."""
    global _bundled_only
    if _bundled_only is None:
        _bundled_only = DestinationStore()
    return _bundled_only
