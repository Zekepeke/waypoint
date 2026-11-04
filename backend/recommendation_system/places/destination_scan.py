"""The scan the stored destination list is built from (scripts/refresh_destinations.py): every settlement, park, World
Heritage Site, famous attraction and ski area worldwide, with what Wikidata and Wikivoyage say about each, rated by
places/destination_rules.py.

Worldwide queries are too heavy for the Wikidata Query Service (they time out by country, even), so they go to QLever
(qlever.dev), a free public SPARQL endpoint over the same Wikidata, which answers each in seconds. Each asks for one
thing (the settlements; the sights; which have an English Wikivoyage guide; heritage designations; resort towns;
capitals) and the answers are joined here: one query asking for everything at once times out. Only English is read
(names, descriptions and Wikivoyage), as the site is in English; every country is covered. The guides' lengths come
from Wikivoyage's own API, 50 titles a request. All of it is free and keyless; the
queries are spaced out and retried when throttled, as the services ask.
"""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections import defaultdict
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Optional

import httpx

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.places.destination_rules import (
    ATTRACTION,
    NATIONAL_PARK,
    PROTECTED_AREA,
    SETTLEMENT,
    SKI_AREA,
    WORLD_HERITAGE,
    Found,
    rate,
)
from recommendation_system.places.destinations import DestinationDataset

logger = logging.getLogger(__name__)

QLEVER_URL = "https://qlever.dev/api/wikidata"
WIKIVOYAGE_API = "https://en.wikivoyage.org/w/api.php"
PREFIXES = (
    "PREFIX wd: <http://www.wikidata.org/entity/> PREFIX wdt: <http://www.wikidata.org/prop/direct/> "
    "PREFIX wikibase: <http://wikiba.se/ontology#> PREFIX rdfs: <http://www.w3.org/2000/01/rdf-schema#> "
    "PREFIX schema: <http://schema.org/>\n"
)
# Wikidata classes of towns that live off tourism (resort town, seaside resort, mountain resort, spa town, tourist city,
# hill station, tourist destination) -> the kind of resort (destination_rules.RESORT_REASONS)
RESORT_CLASSES = {"Q317548": "resort", "Q1021711": "seaside", "Q6925559": "mountain", "Q4946461": "spa",
                  "Q11630531": "tourist", "Q2393184": "hill", "Q1200957": "tourist"}
SIGHT_CLASSES = {"Q46169": NATIONAL_PARK, "Q473972": PROTECTED_AREA, "Q570116": ATTRACTION}
SKI_RESORT, WORLD_HERITAGE_SITE = "Q130003", "Q9259"
# Human settlement, and municipality (Spain's and Italy's cities are typed only as municipalities); a country,
# province or county is neither.
SETTLEMENT_TYPES = "{ ?item wdt:P31/wdt:P279* wd:Q486972 } UNION { ?item wdt:P31/wdt:P279* wd:Q15284 }"
NAMED = ('?item rdfs:label ?label . FILTER(LANG(?label) = "en") ?item wdt:P625 ?co . '
         'OPTIONAL { ?item wdt:P17 ?c . ?c wdt:P297 ?cc . } '
         'OPTIONAL { ?item schema:description ?d . FILTER(LANG(?d) = "en") }')


def _queries(config: RecommenderConfig) -> list[tuple[str, str]]:
    cfg = config.destinations
    settlement_fame = min(cfg.small_min_fame, cfg.town_min_fame)
    sight_fame = min(cfg.sight_min_fame, cfg.draw_min_fame)
    sight_types = " ".join(f"wd:{q}" for q in SIGHT_CLASSES)
    resorts = " ".join(f"wd:{q}" for q in RESORT_CLASSES)
    return [
        ("settlements",
         "SELECT ?item ?label ?sl (MAX(?p) AS ?pop) (SAMPLE(?co) AS ?coord) (SAMPLE(?cc) AS ?country) "
         f"(SAMPLE(?d) AS ?desc) WHERE {{ ?item wdt:P1082 ?p . ?item wikibase:sitelinks ?sl . "
         f"FILTER(?sl >= {settlement_fame}) {SETTLEMENT_TYPES} {NAMED} }} GROUP BY ?item ?label ?sl"),
        ("parks and sights",
         "SELECT ?item ?label ?sl ?type (SAMPLE(?co) AS ?coord) (SAMPLE(?cc) AS ?country) (SAMPLE(?d) AS ?desc) "
         f"WHERE {{ {{ VALUES ?type {{ {sight_types} }} ?item wdt:P31 ?type . }} UNION "
         f"{{ ?item wdt:P31/wdt:P279 wd:Q46169 . BIND(wd:Q46169 AS ?type) }} "
         f"?item wikibase:sitelinks ?sl . FILTER(?sl >= {sight_fame}) {NAMED} }} GROUP BY ?item ?label ?sl ?type"),
        ("World Heritage Sites",  # their own floor: a town's historic center is seldom famous itself
         "SELECT ?item ?label ?sl (SAMPLE(?co) AS ?coord) (SAMPLE(?cc) AS ?country) (SAMPLE(?d) AS ?desc) "
         f"WHERE {{ ?item wdt:P1435 wd:{WORLD_HERITAGE_SITE} . ?item wikibase:sitelinks ?sl . "
         f"FILTER(?sl >= {cfg.whs_min_fame}) {NAMED} }} GROUP BY ?item ?label ?sl"),
        ("ski areas",
         "SELECT ?item ?label ?sl (SAMPLE(?co) AS ?coord) (SAMPLE(?cc) AS ?country) (SAMPLE(?d) AS ?desc) "
         f"WHERE {{ ?item wdt:P31 wd:{SKI_RESORT} . ?item wikibase:sitelinks ?sl . "
         f"FILTER(?sl >= {cfg.ski_area_min_fame}) {NAMED} }} GROUP BY ?item ?label ?sl"),
        ("heritage designations", "SELECT ?item ?her WHERE { ?item wdt:P1082 [] ; wdt:P1435 ?her . }"),
        ("resort towns", f"SELECT ?item ?tc WHERE {{ VALUES ?tc {{ {resorts} }} ?item wdt:P31 ?tc . }}"),
        ("capitals", "SELECT ?item WHERE { ?c wdt:P297 [] ; wdt:P36 ?item . }"),
        ("English Wikivoyage guides",
         "SELECT ?item ?title WHERE { ?wv schema:about ?item ; schema:isPartOf <https://en.wikivoyage.org/> ; "
         "schema:name ?title . }"),
    ]


def _value(row: dict[str, Any], key: str) -> str:
    return str((row.get(key) or {}).get("value", ""))


def _qid(row: dict[str, Any], key: str = "item") -> str:
    return _value(row, key).rsplit("/", 1)[-1]


def _point(text: str) -> Optional[LatLng]:
    """'POINT(-71.05 42.36)' -> LatLng(42.36, -71.05)."""
    match = re.search(r"\(\s*(-?[\d.]+)\s+(-?[\d.]+)\s*\)", text)
    if not match:
        return None
    lng, lat = float(match.group(1)), float(match.group(2))
    return LatLng(lat, lng) if -90 <= lat <= 90 and -180 <= lng <= 180 else None


def _found(row: dict[str, Any], kind: str) -> Optional[Found]:
    qid, location = _qid(row), _point(_value(row, "coord"))
    if not re.fullmatch(r"Q\d+", qid) or location is None:
        return None
    try:
        fame = int(float(_value(row, "sl")))
        population = int(float(_value(row, "pop"))) if _value(row, "pop") else None
    except ValueError:
        return None
    return Found(qid=qid, name=_value(row, "label") or qid, location=location, kind=kind, fame=fame,
                 population=population, country=_value(row, "country").lower() or None,
                 description=_value(row, "desc")[:160] or None)


async def _with_retries(
    label: str, call: Callable[[], Awaitable[httpx.Response]], log: Callable[[str], None],
    backoff_s: tuple[float, ...], sleep: Callable[[float], Awaitable[None]],
) -> httpx.Response:
    for attempt in range(len(backoff_s) + 1):
        try:
            res = await call()
            if res.status_code == 200:
                return res
            problem = f"HTTP {res.status_code} {' '.join(res.text[:120].split())}".strip()
        except httpx.HTTPError as exc:
            problem = type(exc).__name__
        if attempt == len(backoff_s):
            raise RuntimeError(f"The {label} query failed {attempt + 1} times ({problem})")
        log(f"  {label}: {problem}, trying again in {backoff_s[attempt]:.0f} s")
        await sleep(backoff_s[attempt])
    raise AssertionError("unreachable")


async def guide_lengths(
    http: httpx.AsyncClient, user_agent: str, titles: list[str], log: Callable[[str], None] = print,
    pause_s: float = 0.2, backoff_s: tuple[float, ...] = (15, 45, 90),
    sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> dict[str, int]:
    """The length of each English Wikivoyage guide (characters of wikitext), by the title asked for, following
    redirects."""
    out: dict[str, int] = {}
    unique = list(dict.fromkeys(titles))
    for start in range(0, len(unique), 50):
        batch = unique[start:start + 50]
        if start:
            await sleep(pause_s)
        res = await _with_retries(
            "Wikivoyage guide length",
            lambda: http.post(WIKIVOYAGE_API, data={"action": "query", "prop": "info", "titles": "|".join(batch),
                                                    "redirects": "1", "format": "json", "formatversion": "2"},
                              headers={"User-Agent": user_agent}, timeout=60),
            log, backoff_s, sleep)
        query = res.json().get("query") or {}
        renamed = {r["from"]: r["to"] for r in (query.get("normalized") or []) + (query.get("redirects") or [])}
        lengths = {p.get("title"): int(p.get("length") or 0) for p in query.get("pages") or [] if not p.get("missing")}
        for title in batch:
            final = title
            for _ in range(3):  # normalized, then redirected
                final = renamed.get(final, final)
            out[title] = lengths.get(final, 0)
        if start and start % 5000 == 0:
            log(f"  Wikivoyage guide lengths: {start} of {len(unique)}")
    return out


async def scan_world(
    http: httpx.AsyncClient, user_agent: str, config: RecommenderConfig,
    log: Callable[[str], None] = print, pause_s: float = 10.0, backoff_s: tuple[float, ...] = (30, 90, 180, 300),
    timeout_s: float = 120, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> DestinationDataset:
    """Everything found (`find_world`), rated."""
    found = await find_world(http, user_agent, config, log=log, pause_s=pause_s, backoff_s=backoff_s,
                             timeout_s=timeout_s, sleep=sleep)
    return rate_found(found, config)


def rate_found(found: list[Found], config: RecommenderConfig) -> DestinationDataset:
    return DestinationDataset(datetime.now(timezone.utc).strftime("%Y-%m-%d"), rate(found, config))


async def find_world(
    http: httpx.AsyncClient, user_agent: str, config: RecommenderConfig,
    log: Callable[[str], None] = print, pause_s: float = 10.0, backoff_s: tuple[float, ...] = (30, 90, 180, 300),
    timeout_s: float = 120, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
) -> list[Found]:
    """Run the queries one after another, then the guide lengths: every place with its signals, before rating (kept
    by the script with --found, so the rules can be tuned without scanning again). Every query has to succeed: a
    list missing its towns or its guides would be worse than the old one."""
    answers: dict[str, list[dict[str, Any]]] = {}
    for index, (label, query) in enumerate(_queries(config)):
        if index:
            await sleep(pause_s)
        started = time.monotonic()
        res = await _with_retries(
            label,
            lambda: http.get(QLEVER_URL, params={"query": PREFIXES + query}, timeout=timeout_s,
                             headers={"User-Agent": user_agent, "Accept": "application/sparql-results+json"}),
            log, backoff_s, sleep)
        rows = list((res.json().get("results") or {}).get("bindings") or [])
        log(f"  {label}: {len(rows)} rows in {time.monotonic() - started:.0f} s")
        answers[label] = rows

    found: list[Found] = []
    for row in answers["settlements"]:
        if (f := _found(row, SETTLEMENT)) is not None:
            found.append(f)
    for row in answers["parks and sights"]:
        if (f := _found(row, SIGHT_CLASSES.get(_qid(row, "type"), NATIONAL_PARK))) is not None:
            found.append(f)
    for row in answers["World Heritage Sites"]:
        if (f := _found(row, WORLD_HERITAGE)) is not None:
            found.append(f)
    for row in answers["ski areas"]:
        if (f := _found(row, SKI_AREA)) is not None:
            found.append(f)

    heritage: dict[str, set[str]] = defaultdict(set)
    for row in answers["heritage designations"]:
        heritage[_qid(row)].add(_qid(row, "her"))
    resorts = {_qid(row): RESORT_CLASSES.get(_qid(row, "tc")) for row in answers["resort towns"]}
    capitals = {_qid(row) for row in answers["capitals"]}
    en_titles = {_qid(row): _value(row, "title") for row in answers["English Wikivoyage guides"]}

    titles = [en_titles[f.qid] for f in found if f.qid in en_titles]
    log(f"Reading the length of {len(set(titles))} English Wikivoyage guides...")
    lengths = await guide_lengths(http, user_agent, titles, log=log, backoff_s=backoff_s, sleep=sleep)
    for f in found:
        designations = heritage.get(f.qid, set())
        f.heritage = bool(designations)
        f.world_heritage = f.world_heritage or WORLD_HERITAGE_SITE in designations
        f.resort = resorts.get(f.qid)
        f.capital = f.qid in capitals
        f.guide_chars = lengths.get(en_titles.get(f.qid, ""), 0)
    return found


def found_to_json(found: list[Found]) -> list[dict[str, Any]]:
    return [{**{k: v for k, v in vars(f).items() if k != "location"}, "lat": f.location.lat, "lng": f.location.lng}
            for f in found]


def found_from_json(rows: list[dict[str, Any]]) -> list[Found]:
    return [Found(location=LatLng(r.pop("lat"), r.pop("lng")), **r) for r in (dict(row) for row in rows)]
