"""A stored list of the places worth a trip of their own, so a round trip's way home needs no live Wikidata query.

The wide query that finds them takes 4 to 55 seconds and fails in dense areas (opendata.search_destinations), so it
is run once, by scripts/refresh_destinations.py, and its answer kept: one compressed document in Firestore
(datasets/destinations_us) and a copy in the repository (data/destinations_us.json) to fall back on. Reading it costs
at most one Firestore read per process per day (`DestinationStore`), and a lookup is a distance filter in memory.

For now it covers the United States (cities of search.round_trip.min_population and up, national parks, World
Heritage Sites, famous attractions). Anywhere else, `covers` is False and the live query runs as before.
"""

from __future__ import annotations

import asyncio
import copy
import gzip
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Awaitable, Callable, Optional

import httpx

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.geo import haversine_km
from recommendation_system.places.parsing import place_id
from recommendation_system.places.wikimedia import WIKIDATA_SPARQL, destination_places

logger = logging.getLogger(__name__)

FORMAT = 1
COLLECTION, DOCUMENT = "datasets", "destinations_us"
BUNDLED = Path(__file__).resolve().parent.parent / "data" / "destinations_us.json"
# (south, west, north, east): the contiguous states, Alaska and Hawaii. A search centered inside one of these is
# answered from the list; the live query covers everywhere else (and Canada and Mexico's side of a border).
US_BOXES: tuple[tuple[float, float, float, float], ...] = (
    (24.0, -125.5, 49.9, -66.5), (51.0, -170.0, 72.0, -129.0), (18.5, -161.0, 22.5, -154.0))


@dataclass
class DestinationDataset:
    country: str
    built_at: str
    boxes: tuple[tuple[float, float, float, float], ...]
    places: list[Place]

    def covers(self, center: LatLng) -> bool:
        return any(s <= center.lat <= n and w <= center.lng <= e for s, w, n, e in self.boxes)

    def near(self, center: LatLng, radius_km: float) -> list[Place]:
        """The places within radius_km of the center, most famous first (copies: callers may keep them)."""
        found = [p for p in self.places if haversine_km(center, p.location) <= radius_km]
        return [copy.copy(p) for p in sorted(found, key=lambda p: -p.notability)]

    def to_dict(self) -> dict[str, Any]:
        return {
            "format": FORMAT, "country": self.country, "builtAt": self.built_at, "boxes": [list(b) for b in self.boxes],
            # [wikidata id, name, lat, lng, kind, editions, population, description]: short, as it is stored whole
            "places": [[p.wikidata, p.name, round(p.location.lat, 4), round(p.location.lng, 4), p.primary_type,
                        p.notability, p.population, p.summary] for p in self.places],
        }

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> "DestinationDataset":
        if data.get("format") != FORMAT:
            raise ValueError(f"destination list format {data.get('format')!r} is not {FORMAT}")
        places = [Place(id=place_id(qid, None, None, f"wd{qid}"), name=name, location=LatLng(lat, lng), types=(kind,),
                        primary_type=kind, summary=description, wikidata=qid, notability=links, population=pop,
                        country_code=str(data["country"]).lower())
                  for qid, name, lat, lng, kind, links, pop, description in data["places"]]
        return cls(str(data["country"]), str(data.get("builtAt", "")), tuple(tuple(b) for b in data["boxes"]), places)

    def to_bytes(self) -> bytes:
        """gzip of the compact JSON: what is stored in the Firestore document."""
        return gzip.compress(json.dumps(self.to_dict(), separators=(",", ":"), ensure_ascii=False).encode("utf-8"))

    @classmethod
    def from_bytes(cls, payload: bytes) -> "DestinationDataset":
        return cls.from_dict(json.loads(gzip.decompress(payload).decode("utf-8")))

    def to_firestore(self) -> dict[str, Any]:
        return {"format": FORMAT, "country": self.country, "builtAt": self.built_at, "count": len(self.places),
                "payload": self.to_bytes()}


def read_bundled(path: Path = BUNDLED) -> Optional[DestinationDataset]:
    try:
        return DestinationDataset.from_dict(json.loads(path.read_text(encoding="utf-8")))
    except FileNotFoundError:
        return None
    except (ValueError, KeyError, TypeError) as exc:
        logger.warning("The bundled destination list %s is unreadable: %r", path, exc)
        return None


def decode_stored(document: Optional[dict[str, Any]]) -> Optional[DestinationDataset]:
    """The dataset in a datasets/destinations_us document's data, or None (no document, or not one we can read)."""
    payload = (document or {}).get("payload")
    if not payload:
        return None
    try:
        return DestinationDataset.from_bytes(bytes(payload))
    except (OSError, ValueError, KeyError, TypeError) as exc:
        logger.warning("The stored destination list is unreadable: %r", exc)
        return None


class DestinationStore:
    """The list for this process: read from Firestore at most once per `ttl_s` (one document read; a failed read is
    tried again after `retry_s`), else from the bundled copy. Everyone asking at once shares one load."""

    def __init__(
        self, read_stored: Optional[Callable[[], Optional[dict[str, Any]]]] = None, ttl_s: float = 86_400,
        retry_s: float = 300, bundled: Path = BUNDLED,
    ) -> None:
        self._read_stored = read_stored
        self._ttl_s, self._retry_s, self._bundled = ttl_s, retry_s, bundled
        self._data: Optional[DestinationDataset] = None
        self._valid_until = 0.0
        self._lock = asyncio.Lock()
        self.stored_reads = 0  # Firestore reads made: how often it is asked is what this exists to keep low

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


# ---- the scan that builds the list (scripts/refresh_destinations.py) -------------------------------------------


def _queries(config: RecommenderConfig) -> list[tuple[str, str]]:
    """The Wikidata queries for the United States, one per kind of place. Scoped by country, not by a circle: a
    circle makes the service list everything near it before filtering, a country scan goes straight to the
    class or the population."""
    cfg = config.road_trip.round_trip
    us = "?item wdt:P17 wd:Q30 ."

    def tail(editions: int) -> str:
        return (f'?item wikibase:sitelinks ?sl . FILTER(?sl >= {editions}) '
                '?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "en") '
                'OPTIONAL { ?item schema:description ?itemDescription . FILTER(LANG(?itemDescription) = "en") } '
                '?item wdt:P625 ?co . BIND(geof:latitude(?co) AS ?lat) BIND(geof:longitude(?co) AS ?lng)')

    classes = " ".join(f"wd:{c}" for c in cfg.classes)
    return [
        ("cities", f"SELECT ?item ?itemLabel ?itemDescription ?sl ?pop ?lat ?lng WHERE {{ {us} ?item wdt:P1082 ?pop . "
                   f"FILTER(?pop >= {cfg.min_population}) {tail(cfg.min_notability)} }} LIMIT 3000"),
        ("national parks and protected areas",
         f"SELECT ?item ?itemLabel ?itemDescription ?sl ?lat ?lng WHERE {{ {us} VALUES ?type {{ {classes} }} "
         f"?item wdt:P31 ?type . {tail(cfg.min_sight_notability)} }} LIMIT 3000"),
        ("World Heritage Sites",
         f"SELECT ?item ?itemLabel ?itemDescription ?sl ?lat ?lng WHERE {{ {us} ?item wdt:P1435 wd:Q9259 . "
         f"{tail(cfg.min_sight_notability)} }} LIMIT 1000"),
    ]


async def scan_united_states(
    http: httpx.AsyncClient, user_agent: str, config: RecommenderConfig,
    log: Callable[[str], None] = print, pause_s: float = 5.0, backoff_s: tuple[float, ...] = (15, 45, 90),
    timeout_s: float = 110,
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> DestinationDataset:
    """Run the queries one after another (politely: Wikimedia throttles bursts), each tried again after a wait when it
    is throttled or the service gives up on it. Every query has to succeed: a list missing its cities would be
    worse than the old one."""
    rows: list[dict[str, Any]] = []
    for index, (label, query) in enumerate(_queries(config)):
        if index:
            await sleep(pause_s)
        for attempt in range(len(backoff_s) + 1):
            started = time.monotonic()
            try:
                res = await http.get(WIKIDATA_SPARQL, params={"query": query, "format": "json"}, timeout=timeout_s,
                                     headers={"User-Agent": user_agent, "Accept": "application/sparql-results+json"})
                if res.status_code == 200:
                    found = list((res.json().get("results") or {}).get("bindings") or [])
                    log(f"  {label}: {len(found)} rows in {time.monotonic() - started:.0f} s")
                    rows += found
                    break
                problem = f"HTTP {res.status_code}"
            except (httpx.HTTPError, ValueError) as exc:
                problem = type(exc).__name__
            if attempt == len(backoff_s):
                raise RuntimeError(f"The Wikidata query for {label} failed {attempt + 1} times ({problem})")
            log(f"  {label}: {problem}, trying again in {backoff_s[attempt]:.0f} s")
            await sleep(backoff_s[attempt])

    places = destination_places(rows, config)
    for place in places:
        place.country_code = "us"
    return DestinationDataset("us", datetime.now(timezone.utc).strftime("%Y-%m-%d"), US_BOXES, places)
