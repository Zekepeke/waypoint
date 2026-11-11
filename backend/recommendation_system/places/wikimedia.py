"""Wikipedia: which places near a point are famous, what they are, and a photo. No key, no quota; free.

Two rounds per landmark search, both small:

1. Wikipedia's geosearch, once per sort in search.landmark_sorts. It returns at most 500 articles within
   10 km: sorted by distance, those cover only ~1 km of a dense city center; sorted by relevance, they are
   the area's best-known articles anywhere in the 10 km (the British Museum and the Tower of London from
   one point). The same call carries each article's length, short description ("Basilica under
   construction since 1882 in Barcelona, Spain"), lead image and Wikidata id. The description says what
   it is: keyword rules (sources.wikipedia_types), with clubs, events, schools, settlements and the like
   dropped first (sources.wikipedia_exclude), and streets, stadiums, office towers and the like kept only
   when famous (sources.wikipedia_famous_only).
2. For the longest sources.landmark_fame_lookups of those, Wikidata gives fame (`Place.notability`): how
   many Wikipedia language editions cover the place. Sagrada Familia ~110, Park Guell 55, La Boqueria 26;
   a local curiosity 2-3. Article length alone ranks badly (a demolished house outranked La Boqueria).
   Lookups are pooled across concurrent searches, 50 ids per call; OSM places with a wikidata tag use the
   same lookup (`sitelink_counts`).

Ids are `wd_<Wikidata id>`, the same id an OSM place with that wikidata tag gets, so the two sightings merge.
"""

from __future__ import annotations

import asyncio
import logging
import re
from typing import Any, Iterable, Optional
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

import httpx

from app.errors import PlacesUnavailable
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.geo import haversine_km
from recommendation_system.places.parsing import place_id

logger = logging.getLogger(__name__)

WIKIPEDIA_API = "https://{lang}.wikipedia.org/w/api.php"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
WIKIDATA_SPARQL = "https://query.wikidata.org/sparql"
BATCH = 50  # wbgetentities ids per call
# Concurrent landmark searches (a road trip runs dozens) pool their fame lookups: ids asked for within this
# window go out together, 50 per call, instead of one small call per search.
BATCH_WINDOW_S = 0.05
COMMONS_FILE = "https://commons.wikimedia.org/wiki/Special:FilePath/{name}?width=800"
MAX_GEOSEARCH_M = 10_000
RETRIES = 2
MAX_RETRY_WAIT_S = 5.0  # a Retry-After longer than this isn't waited out: the search is given up instead
# Requests at a time from this process, shared by every trip being planned.
WIKIPEDIA_AT_ONCE = 12
WIKIDATA_AT_ONCE = 4
COMMONS_AT_ONCE = 2

# Wikimedia limits requests per server, not per trip: every generation (and trip) running at once shares these.
_shared_limits: dict[tuple[int, str, int], asyncio.Semaphore] = {}


def _shared_limit(kind: str, size: int) -> asyncio.Semaphore:
    """The one semaphore for this kind of Wikimedia request in this event loop (a semaphore can't cross loops)."""
    loop_id = id(asyncio.get_running_loop())
    key = (loop_id, kind, size)
    if key not in _shared_limits:
        for old in [k for k in _shared_limits if k[0] != loop_id]:  # an old loop's are no use any more
            del _shared_limits[old]
        _shared_limits[key] = asyncio.Semaphore(size)
    return _shared_limits[key]


async def throttled_get(http: httpx.AsyncClient, url: str, kind: str, size: int, **kwargs: Any) -> httpx.Response:
    """GET from Wikimedia inside the process-wide limit for `kind` ("wikipedia" or "wikidata"), waiting out one 429 if
    the wait it asks for is short. For callers outside WikimediaClient (place details), so their bursts count against
    the same limit as the searches."""
    for attempt in range(2):
        async with _shared_limit(kind, size):
            res = await http.get(url, **kwargs)
        if res.status_code != 429 or attempt == 1:
            return res
        wait = _retry_wait(res, 0.5)
        if wait > MAX_RETRY_WAIT_S:
            return res
        await asyncio.sleep(wait)
    return res


def _retry_wait(res: httpx.Response, fallback_s: float) -> float:
    """How long Wikimedia asks to wait (its Retry-After, in seconds), else the backoff."""
    try:
        asked = float(res.headers.get("retry-after", ""))
    except ValueError:
        asked = 0.0
    return max(asked, fallback_s)


COMMONS_API = "https://commons.wikimedia.org/w/api.php"
COMMONS_FILE_PREFIX = COMMONS_FILE.split("{name}")[0]
COMMONS_FILE_SUFFIX = COMMONS_FILE.split("{name}")[1]
IMAGEINFO_BATCH = 50  # titles per imageinfo call


def commons_url(file_name: Optional[str]) -> Optional[str]:
    return COMMONS_FILE.format(name=quote(file_name.replace(" ", "_"))) if file_name else None


def commons_file_name(url: Optional[str]) -> Optional[str]:
    """The file a commons_url() link names, else None."""
    if not url or not url.startswith(COMMONS_FILE_PREFIX) or not url.endswith(COMMONS_FILE_SUFFIX):
        return None
    return unquote(url[len(COMMONS_FILE_PREFIX):-len(COMMONS_FILE_SUFFIX)]).replace("_", " ")


def _without_tracking(url: str) -> str:
    """Wikimedia tags image links with utm_ parameters; the same file without them caches as one."""
    parts = urlsplit(url)
    query = [(k, v) for k, v in parse_qsl(parts.query) if not k.startswith("utm_")]
    return urlunsplit((parts.scheme, parts.netloc, parts.path, urlencode(query), parts.fragment))


async def direct_commons_urls(http: httpx.AsyncClient, user_agent: str, urls: Iterable[str],
                              timeout_s: float = 4.0) -> dict[str, Optional[str]]:
    """For commons_url() links, the image file they redirect to. Special:FilePath answers with two redirects that
    browsers can't cache (half a second to two seconds per image, every time a card shows); this is the same
    file (the width Commons serves for 800), straight from its CDN. None for a file Commons says no longer exists
    (its link only 404s). Links it couldn't look up are left out."""
    names = {url: name for url in dict.fromkeys(urls) if (name := commons_file_name(url))}
    if not names:
        return {}
    titles = list(dict.fromkeys(f"File:{n}" for n in names.values()))

    async def batch(part: list[str]) -> dict[str, Optional[str]]:
        res = await throttled_get(http, COMMONS_API, "commons", COMMONS_AT_ONCE, headers={"User-Agent": user_agent},
                                  timeout=timeout_s, params={
            "action": "query", "format": "json", "formatversion": 2, "titles": "|".join(part),
            "prop": "imageinfo", "iiprop": "url", "iiurlwidth": 800,
        })
        res.raise_for_status()
        data = res.json().get("query") or {}
        renamed = {n["to"]: n["from"] for n in data.get("normalized") or []}
        found: dict[str, Optional[str]] = {}
        for page in data.get("pages") or []:
            title = page.get("title", "")
            info = (page.get("imageinfo") or [{}])[0]
            if info.get("thumburl"):
                found[renamed.get(title, title)] = _without_tracking(str(info["thumburl"]))
            elif page.get("missing"):  # deleted from Commons
                found[renamed.get(title, title)] = None
        return found

    parts = await asyncio.gather(*(batch(titles[i:i + IMAGEINFO_BATCH])
                                   for i in range(0, len(titles), IMAGEINFO_BATCH)), return_exceptions=True)
    by_title: dict[str, Optional[str]] = {}
    for part in parts:
        if isinstance(part, BaseException):
            logger.warning("Commons image lookup failed: %r", part)
        else:
            by_title.update(part)
    return {url: by_title[f"File:{name}"] for url, name in names.items() if f"File:{name}" in by_title}


# "county seat", "state capital", "district town"...: the seat of a region is a town. Kept: the word naming the town.
SEAT_OF_A_REGION = re.compile(
    r"\b(?:county|state|provincial|province|regional|region|district|departmental|prefectural|municipal)\s+"
    r"(seat|capital|town|city|centre|center)\b")


def is_region(description: str, region_words: Iterable[str]) -> bool:
    """Whether a lowercase description names a region, not a place to go: its head noun (what comes before "in", "of",
    a comma...) is a county, state, department and the like. "French department" and "region of Italy" are regions;
    "capital city of Colorado" and "city in the department of Isere" are not, and nor is a town that is the seat or
    capital of one ("county seat of Monroe County": Key West)."""
    description = SEAT_OF_A_REGION.sub(r"\1", description)
    head = re.split(r"\b(?:in|of|and|within|located)\b|[,(;]", description, maxsplit=1)[0].strip()
    if not head:  # "of ..." or "in ...": nothing before it to go on
        head = description
    words = set(region_words)
    # Whole words only: "consolidated city-county" (Denver) is a city, not a county.
    return any(token.strip(".,") in words for token in head.split())


def destination_places(rows: Iterable[dict[str, Any]], config: RecommenderConfig) -> list[Place]:
    """Places from Wikidata Query Service rows (item, itemLabel, itemDescription, sl, lat, lng, and pop for
    settlements), most famous first: regions (counties, states, departments) dropped, each tagged city, national
    park or tourist attraction, with its population and how many Wikipedia editions cover it."""
    excluded = tuple(config.road_trip.round_trip.exclude_descriptions)
    found: dict[str, Place] = {}
    for row in rows:
        qid = str((row.get("item") or {}).get("value", "")).rsplit("/", 1)[-1]
        if not re.fullmatch(r"Q\d+", qid) or qid in found:
            continue
        description = (row.get("itemDescription") or {}).get("value", "")
        text = description.lower()
        if is_region(text, excluded) or "list of" in text:
            continue
        try:
            lat, lng = float(row["lat"]["value"]), float(row["lng"]["value"])
            links = int(row["sl"]["value"])
        except (KeyError, ValueError):
            continue
        name = (row.get("itemLabel") or {}).get("value") or qid
        if "national park" in text or "national monument" in text or "world heritage" in text:
            kind = "national_park"
        elif row.get("pop"):
            kind = "city"
        else:
            kind = "tourist_attraction"
        try:
            population = int(float(row["pop"]["value"])) if row.get("pop") else None
        except (KeyError, ValueError):
            population = None
        found[qid] = Place(id=place_id(qid, None, None, f"wd{qid}"), name=clean_title(name),
                           location=LatLng(lat, lng), types=(kind,), primary_type=kind, summary=description or None,
                           wikidata=qid, notability=links, population=population)
    return sorted(found.values(), key=lambda p: -p.notability)


def clean_title(title: str) -> str:
    """'Half Dome (Yosemite)' -> 'Half Dome'."""
    return re.sub(r"\s*\([^)]*\)$", "", title).strip() or title


def _has_word(text: str, phrase: str) -> bool:
    return re.search(rf"\b{re.escape(phrase)}\b", text) is not None


def _what(description: str, config: RecommenderConfig) -> str:
    """The part of a description saying what the place is, not where: "Building in Wichita Falls, Texas" is a
    building, not a waterfall; "Ancient citadel above the city of Athens" is a citadel, not a city."""
    words = "|".join(re.escape(w) for w in config.sources.wikipedia_location_words)
    return re.split(rf"\b(?:{words})\b", description.lower(), maxsplit=1)[0]


def famous_only(description: Optional[str], config: RecommenderConfig) -> bool:
    """Whether the article is a kind of place only worth planning when famous (a street, a stadium, an office
    tower: sources.wikipedia_famous_only)."""
    if not description:
        return False
    text = _what(description, config)
    return any(_has_word(text, phrase) for phrase in config.sources.wikipedia_famous_only)


CLOSED_RANGE = re.compile(r"\(\s*\d{3,4}\s*[–-]\s*\d{3,4}(?:/\d{2,4})?\s*\)")


def gone(description: Optional[str], config: RecommenderConfig) -> bool:
    """Whether the article is about a place that no longer exists (sources.wikipedia_gone)."""
    if not description:
        return False
    text = description.lower()
    if re.search(r"\bruins?\b", text):  # what's left of it is the sight
        return False
    return (text.startswith("former ") or CLOSED_RANGE.search(text) is not None
            or any(_has_word(text, phrase) for phrase in config.sources.wikipedia_gone)
            or any(_has_word(text, phrase) for phrase in config.sources.place_gone_phrases))


def extra_types(description: Optional[str], config: RecommenderConfig) -> list[str]:
    """More Waypoint types the description implies (sources.wikipedia_extra_types): an art museum is an art gallery too."""
    text = (description or "").lower()
    return [t for phrase, types in config.sources.wikipedia_extra_types.items() if _has_word(text, phrase) for t in types]


def classify(title: str, description: Optional[str], config: RecommenderConfig) -> Optional[str]:
    """The Waypoint type for an article from its short description, or None to drop it (not a place we plan,
    or no description to tell). Famous-only kinds are tourist attractions (the caller checks they're famous
    enough); otherwise exclusions are checked first, then sources.wikipedia_types in order."""
    src = config.sources
    if not description or title.lower().startswith("list of") or gone(description, config):
        return None
    if famous_only(description, config):
        return "tourist_attraction"
    text = _what(description, config)
    if any(_has_word(text, phrase) for phrase in src.wikipedia_exclude):
        return None
    for rule in src.wikipedia_types:
        if any(_has_word(text, phrase) for phrase in rule.keywords):
            return rule.type
    return None


def fold_nearby(places: list[Place], within_m: float) -> list[Place]:
    """Most notable first, with any landmark within `within_m` of a more notable one folded into it as a
    part of the visit: the Pietà is part of a visit to St. Peter's, not a stop of its own."""
    kept: list[Place] = []
    for place in sorted(places, key=lambda p: -p.notability):
        host = next((k for k in kept if haversine_km(k.location, place.location) * 1000 <= within_m), None)
        if host is None:
            kept.append(place)
        else:
            host.includes = (*host.includes, place.name)
    return kept


class WikimediaClient:
    def __init__(self, http: httpx.AsyncClient, config: RecommenderConfig, user_agent: str,
                 language: str = "en", wikipedia_concurrency: int = WIKIPEDIA_AT_ONCE,
                 wikidata_concurrency: int = WIKIDATA_AT_ONCE,
                 retry_delay_s: float = 0.5) -> None:
        self._http = http
        self._config = config
        self._headers = {"User-Agent": user_agent}
        self._language = language
        # Geosearch is light and Wikipedia tolerates bursts; Wikidata rate-limits sooner (429s past ~40 at once). The
        # limits are shared by every client in the process (see _shared_limit), since Wikimedia counts per server.
        self._wikipedia_concurrency = wikipedia_concurrency
        self._wikidata_concurrency = wikidata_concurrency
        self._retry_delay_s = retry_delay_s
        # Sitelink counts by Wikidata id, fetched or in flight: overlapping landmark searches share them.
        self._sitelinks: dict[str, asyncio.Future[int]] = {}
        self._pending: list[str] = []  # ids waiting for the next pooled lookup
        self._flush: Optional[asyncio.Task[None]] = None
        self.request_count = 0

    async def _get(self, url: str, params: dict[str, Any]) -> dict[str, Any]:
        limit = (_shared_limit("wikidata", self._wikidata_concurrency) if url == WIKIDATA_API
                 else _shared_limit("wikipedia", self._wikipedia_concurrency))
        for attempt in range(RETRIES + 1):
            async with limit:
                self.request_count += 1
                try:
                    res = await self._http.get(url, params={**params, "format": "json"}, headers=self._headers)
                except httpx.HTTPError as exc:
                    logger.warning("Wikimedia request failed: %r", exc)
                    raise PlacesUnavailable() from exc
            if res.status_code == 429 and attempt < RETRIES:
                wait = _retry_wait(res, self._retry_delay_s * 2 ** attempt)
                if wait > MAX_RETRY_WAIT_S:
                    logger.warning("Wikimedia asks to wait %.0fs; giving this search up", wait)
                    raise PlacesUnavailable()
                await asyncio.sleep(wait)
                continue
            if res.status_code != 200:
                logger.warning("Wikimedia %s returned %s: %s", url, res.status_code, res.text[:200])
                raise PlacesUnavailable()
            return res.json()
        raise PlacesUnavailable()

    async def sitelink_counts(self, qids: list[str]) -> dict[str, int]:
        """How many Wikipedia editions cover each item (0 when unknown). Ids are queued and looked up together
        with those of other searches running at the same time (BATCH_WINDOW_S), 50 per call; an id another
        search already asked for is awaited, not asked for again. Never raises: unknown fame scores as obscure."""
        if not qids:
            return {}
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
            entities: dict[str, Any] = {}
            try:
                data = await self._get(WIKIDATA_API, {"action": "wbgetentities", "ids": "|".join(chunk),
                                                      "props": "sitelinks"})
                entities = data.get("entities") or {}
            except Exception as exc:  # any failure (even a malformed body) must still resolve the waiters
                logger.warning("Wikidata fame lookup failed: %r", exc)
            finally:
                for qid in chunk:
                    future = self._sitelinks[qid]
                    if not future.done():
                        future.set_result(len((entities.get(qid) or {}).get("sitelinks") or {}))

        await asyncio.gather(*(batch(missing[i:i + BATCH]) for i in range(0, len(missing), BATCH)))

    async def _geosearch(self, center: LatLng, radius_km: float, sort: str) -> list[dict[str, Any]]:
        data = await self._get(WIKIPEDIA_API.format(lang=self._language), {
            "action": "query", "formatversion": 2, "generator": "geosearch",
            "ggscoord": f"{center.lat}|{center.lng}", "ggsradius": min(MAX_GEOSEARCH_M, round(radius_km * 1000)),
            "ggslimit": 500, "ggssort": sort, "prop": "pageprops|info|coordinates|description",
            "ppprop": "wikibase_item|page_image_free", "colimit": 500,
        })
        return list((data.get("query") or {}).get("pages") or [])

    async def _sparql(self, query: str, timeout_s: float) -> list[dict[str, Any]]:
        """Rows of one Wikidata Query Service request. A throttled or briefly failing answer is tried once more; a
        timeout is not (the caller asks again over a smaller area)."""
        for attempt in range(2):
            self.request_count += 1
            try:
                res = await self._http.get(WIKIDATA_SPARQL, params={"query": query, "format": "json"},
                                           headers={**self._headers, "Accept": "application/sparql-results+json"},
                                           timeout=timeout_s)
            except httpx.TimeoutException as exc:
                raise PlacesUnavailable() from exc
            except httpx.HTTPError as exc:
                logger.warning("Wikidata destination query failed: %r", exc)
                raise PlacesUnavailable() from exc
            if res.status_code in (403, 429, 502, 503) and attempt == 0:  # 403: Wikimedia's way of throttling
                await asyncio.sleep(self._retry_delay_s * 2)
                continue
            if res.status_code != 200:  # 504: the service gave up on a query that was too big
                raise PlacesUnavailable()
            return list((res.json().get("results") or {}).get("bindings") or [])
        raise PlacesUnavailable()

    async def destinations(self, center: LatLng, radius_km: float) -> list[Place]:
        """Places worth a trip of their own anywhere within radius_km, most famous first: settlements of at least
        road_trip.round_trip.min_population, and national parks, protected areas, World Heritage Sites and tourist
        attractions, all covered by at least min_notability Wikipedia editions. Regions (counties, states) are dropped.

        Two small queries side by side (one big one is several times slower). Dense areas can take longer than the
        timeout; then the same search is made over half, then a quarter of the area. The settlements are what a
        route home needs: parks failing alone doesn't fail the search."""
        cfg = self._config.road_trip.round_trip
        classes = " ".join(f"wd:{c}" for c in cfg.classes if re.fullmatch(r"Q\d+", c))
        point = f"Point({center.lng} {center.lat})"

        def area(r: float) -> str:
            return (f'SERVICE wikibase:around {{ ?item wdt:P625 ?c . bd:serviceParam wikibase:center "{point}"'
                    f'^^geo:wktLiteral . bd:serviceParam wikibase:radius "{r:.0f}" . }}')

        def tail(editions: int) -> str:
            return (f'?item wikibase:sitelinks ?sl . FILTER(?sl >= {editions}) '
                    f'?item rdfs:label ?itemLabel . FILTER(LANG(?itemLabel) = "{self._language}") '
                    f'OPTIONAL {{ ?item schema:description ?itemDescription . FILTER(LANG(?itemDescription) = "{self._language}") }} '
                    f'?item wdt:P625 ?co . BIND(geof:latitude(?co) AS ?lat) BIND(geof:longitude(?co) AS ?lng)')
        settlements = lambda r: (f"SELECT ?item ?itemLabel ?itemDescription ?sl ?pop ?lat ?lng WHERE {{ {area(r)} "
                                 f"?item wdt:P1082 ?pop . FILTER(?pop >= {cfg.min_population}) "
                                 f"{tail(cfg.min_notability)} }} LIMIT 300")
        sights = lambda r: (f"SELECT ?item ?itemLabel ?itemDescription ?sl ?lat ?lng WHERE {{ {area(r)} "
                            f"VALUES ?type {{ {classes} }} ?item wdt:P31 ?type . "
                            f"{tail(cfg.min_sight_notability)} }} LIMIT 200")

        rows: list[dict[str, Any]] = []
        for r in (radius_km, radius_km / 2, radius_km / 4):
            if r < 40:
                break
            towns, parks = await asyncio.gather(self._sparql(settlements(r), cfg.query_timeout_s),
                                                self._sparql(sights(r), cfg.query_timeout_s), return_exceptions=True)
            if isinstance(towns, BaseException):
                logger.warning("Wikidata settlement query over %.0f km failed: %r", r, towns)
                continue
            rows = [*towns, *([] if isinstance(parks, BaseException) else parks)]
            break
        else:
            raise PlacesUnavailable()

        return destination_places(rows, self._config)

    async def landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        """Notable places near the point, most famous first: Wikipedia articles with coordinates (nearest, and
        most relevant: search.landmark_sorts) whose description says they're a kind of place we plan, covered
        by at least sources.landmark_min_notability Wikipedia editions (landmark_famous_notability for
        famous-only kinds), checked for sources.landmark_fame_lookups articles per sort. A landmark right
        next to a more notable one is folded into it (sources.landmark_merge_m)."""
        sorts = self._config.search.landmark_sorts
        found = await asyncio.gather(*(self._geosearch(center, radius_km, sort) for sort in sorts),
                                     return_exceptions=True)
        if all(isinstance(f, BaseException) for f in found):
            raise next(f for f in found if isinstance(f, BaseException))

        src = self._config.sources
        not_sights = set(self._config.meal_types()) | set(self._config.road_trip.lodging_types)
        chosen: dict[str, tuple[dict[str, Any], str, str]] = {}  # by Wikidata id, so the two sorts don't repeat
        for sort, pages in zip(sorts, found):
            if isinstance(pages, BaseException):
                continue
            candidates = []
            for page in pages:
                qid = (page.get("pageprops") or {}).get("wikibase_item")
                if not qid or not page.get("coordinates"):
                    continue
                kind = classify(page.get("title", ""), page.get("description"), self._config)
                if kind is not None:
                    candidates.append((page, qid, kind))
            # Each sort gets its own share of the fame lookups: by relevance, in Wikipedia's own ranking (the
            # Statue of Liberty is 5th from lower Manhattan, 128th by article length); by distance, the longest.
            if sort == "relevance":
                candidates.sort(key=lambda c: int(c[0].get("index") or 0))
            else:
                candidates.sort(key=lambda c: -int(c[0].get("length") or 0))
            for page, qid, kind in candidates[: src.landmark_fame_lookups]:
                chosen.setdefault(qid, (page, qid, kind))
        candidates = list(chosen.values())
        fame = await self.sitelink_counts(list(chosen))

        places: list[Place] = []
        for page, qid, kind in candidates:
            needed = (src.landmark_famous_notability if famous_only(page.get("description"), self._config)
                      else src.landmark_min_notability)
            if fame.get(qid, 0) < needed:
                continue
            coords = page["coordinates"][0]
            props = page.get("pageprops") or {}
            # Notable and a kind of place we plan: a sight, whatever else it is (Park Guell is a "park"),
            # so it matches sightseeing too. Famous restaurants stay meal spots.
            types = (kind,) if kind in not_sights or kind == "tourist_attraction" else (kind, "tourist_attraction")
            types = tuple(dict.fromkeys((types[0], *extra_types(page.get("description"), self._config), *types[1:])))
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
        return fold_nearby(places, src.landmark_merge_m)
