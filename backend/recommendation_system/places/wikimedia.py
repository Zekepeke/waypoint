"""Wikipedia: which places near a point are famous, what they are, and a photo. No key, no quota; free.

Two rounds per landmark search, both small:

1. Wikipedia's geosearch returns up to 500 articles with coordinates within 10 km, and the same call carries
   each article's length, short description ("Basilica under construction since 1882 in Barcelona, Spain"),
   lead image and Wikidata id. The description says what it is: keyword rules (sources.wikipedia_types),
   with clubs, events, schools, districts and the like dropped first (sources.wikipedia_exclude).
2. For the longest sources.landmark_fame_lookups of those, one batch call to Wikidata gives fame
   (`Place.notability`): how many Wikipedia language editions cover the place. Sagrada Familia ~110, Park
   Guell 55, La Boqueria 26; a local curiosity 2-3. Article length alone ranks badly (a demolished house
   outranked La Boqueria), so this one lookup is worth its ~1 s.

Ids are `wd_<Wikidata id>`, the same id an OSM place with that wikidata tag gets, so the two sightings merge.

Earlier versions also walked Wikidata's class tree and looked up every OSM place; that was ~65 slow
requests (13 s) per city, so it was dropped to keep generation under 5 s.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Optional
from urllib.parse import quote

import httpx

from app.errors import PlacesUnavailable
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places.parsing import place_id

logger = logging.getLogger(__name__)

WIKIPEDIA_API = "https://{lang}.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
BATCH = 50  # wbgetentities ids per call
# Concurrent landmark searches (a road trip runs dozens) pool their fame lookups: ids asked for within this
# window go out together, 50 per call, instead of one small call per search.
BATCH_WINDOW_S = 0.05
COMMONS_FILE = "https://commons.wikimedia.org/wiki/Special:FilePath/{name}?width=800"
MAX_GEOSEARCH_M = 10_000
RETRIES = 2


def commons_url(file_name: Optional[str]) -> Optional[str]:
    return COMMONS_FILE.format(name=quote(file_name.replace(" ", "_"))) if file_name else None


def clean_title(title: str) -> str:
    """'Half Dome (Yosemite)' -> 'Half Dome'."""
    return re.sub(r"\s*\([^)]*\)$", "", title).strip() or title


def _has_word(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def classify(title: str, description: Optional[str], config: RecommenderConfig) -> Optional[str]:
    """The Waypoint type for an article from its short description, or None to drop it (not a place we plan,
    or no description to tell). Exclusions are checked first, then sources.wikipedia_types in order."""
    src = config.sources
    if not description or title.lower().startswith("list of"):
        return None
    # Only what the thing is, not where: "Building in Wichita Falls, Texas" is a building, not a waterfall.
    text = re.split(r"\b(?:in|near|at|on|by|located)\b", description.lower(), maxsplit=1)[0]
    if any(_has_word(text, phrase) for phrase in src.wikipedia_exclude):
        return None
    for rule in src.wikipedia_types:
        if any(_has_word(text, phrase) for phrase in rule.keywords):
            return rule.type
    return None


class WikimediaClient:
    def __init__(self, http: httpx.AsyncClient, config: RecommenderConfig, user_agent: str,
                 language: str = "en", wikipedia_concurrency: int = 12, wikidata_concurrency: int = 4,
                 retry_delay_s: float = 0.5) -> None:
        self._http = http
        self._config = config
        self._headers = {"User-Agent": user_agent}
        self._language = language
        # Geosearch is light and Wikipedia tolerates bursts; Wikidata rate-limits sooner (429s past ~40 at once).
        self._wikipedia_limit = asyncio.Semaphore(wikipedia_concurrency)
        self._wikidata_limit = asyncio.Semaphore(wikidata_concurrency)
        self._retry_delay_s = retry_delay_s
        # Sitelink counts by Wikidata id, fetched or in flight: overlapping landmark searches share them.
        self._sitelinks: dict[str, asyncio.Future[int]] = {}
        self._pending: list[str] = []  # ids waiting for the next pooled lookup
        self._flush: Optional[asyncio.Task[None]] = None
        self.request_count = 0

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        limit = self._wikidata_limit if url == WIKIDATA_API else self._wikipedia_limit
        for attempt in range(RETRIES + 1):
            async with limit:
                self.request_count += 1
                try:
                    res = await self._http.get(url, params={**params, "format": "json"}, headers=self._headers)
                except httpx.HTTPError as exc:
                    logger.warning("Wikimedia request failed: %r", exc)
                    raise PlacesUnavailable() from exc
            if res.status_code == 429 and attempt < RETRIES:
                await asyncio.sleep(self._retry_delay_s * 2 ** attempt)
                continue
            if res.status_code != 200:
                logger.warning("Wikimedia %s returned %s: %s", url, res.status_code, res.text[:200])
                raise PlacesUnavailable()
            return res.json()
        raise PlacesUnavailable()

    async def _sitelink_counts(self, qids: list[str]) -> dict[str, int]:
        """How many Wikipedia editions cover each item. Ids are queued and looked up together with those of
        other searches running at the same time (BATCH_WINDOW_S), 50 per call; an id another search already
        asked for is awaited, not asked for again."""
        loop = asyncio.get_running_loop()
        for qid in dict.fromkeys(qids):
            if qid not in self._sitelinks:
                self._sitelinks[qid] = loop.create_future()
                self._pending.append(qid)
        if self._pending and self._flush is None:
            self._flush = asyncio.create_task(self._flush_pending())
        wanted = list(dict.fromkeys(qids))
        counts = await asyncio.gather(*(self._sitelinks[q] for q in wanted))
        return dict(zip(wanted, counts))

    async def _flush_pending(self) -> None:
        await asyncio.sleep(BATCH_WINDOW_S)
        missing, self._pending, self._flush = self._pending, [], None

        async def batch(chunk: list[str]) -> None:
            try:
                data = await self._get(WIKIDATA_API, {"action": "wbgetentities", "ids": "|".join(chunk),
                                                      "props": "sitelinks"})
            except PlacesUnavailable:
                data = {}  # fame unknown: these places just score as obscure, the search still counts
            entities = data.get("entities") or {}
            for qid in chunk:
                self._sitelinks[qid].set_result(len((entities.get(qid) or {}).get("sitelinks") or {}))

        await asyncio.gather(*(batch(missing[i:i + BATCH]) for i in range(0, len(missing), BATCH)))

    async def landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        """Notable places near the point, most famous first: Wikipedia articles with coordinates whose
        description says they're a kind of place we plan, covered by at least sources.landmark_min_notability
        Wikipedia editions (checked for the sources.landmark_fame_lookups longest articles)."""
        data = await self._get(WIKIPEDIA_API.format(lang=self._language), {
            "action": "query", "formatversion": 2, "generator": "geosearch",
            "ggscoord": f"{center.lat}|{center.lng}", "ggsradius": min(MAX_GEOSEARCH_M, round(radius_km * 1000)),
            "ggslimit": 500, "prop": "pageprops|info|coordinates|description",
            "ppprop": "wikibase_item|page_image_free", "colimit": 500,
        })
        src = self._config.sources
        not_sights = set(self._config.meal_types()) | set(self._config.road_trip.lodging_types)
        candidates = []
        for page in (data.get("query") or {}).get("pages") or []:
            qid = (page.get("pageprops") or {}).get("wikibase_item")
            if not qid or not page.get("coordinates"):
                continue
            kind = classify(page.get("title", ""), page.get("description"), self._config)
            if kind is not None:
                candidates.append((page, qid, kind))
        candidates.sort(key=lambda c: -int(c[0].get("length") or 0))
        candidates = candidates[: src.landmark_fame_lookups]
        fame = await self._sitelink_counts([qid for _, qid, _ in candidates])

        places: list[Place] = []
        for page, qid, kind in candidates:
            if fame.get(qid, 0) < src.landmark_min_notability:
                continue
            coords = page["coordinates"][0]
            props = page.get("pageprops") or {}
            # Notable and a kind of place we plan: a sight, whatever else it is (Park Guell is a "park"),
            # so it matches sightseeing too, as Google tagged such places. Famous restaurants stay meal spots.
            types = (kind,) if kind in not_sights or kind == "tourist_attraction" else (kind, "tourist_attraction")
            places.append(Place(
                id=place_id(qid, None, None, f"wp{page.get('pageid', '')}"),
                name=clean_title(page["title"]),
                location=LatLng(coords["lat"], coords["lon"]),
                types=types,
                primary_type=kind,
                summary=page.get("description"),
                wikidata=qid,
                notability=fame[qid],
                image_url=commons_url(props.get("page_image_free")),
            ))
        return sorted(places, key=lambda p: -p.notability)
