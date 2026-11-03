"""What each place in a plan is, so the traveler can read up on it without leaving Waypoint (a non-functional
requirement): a short paragraph about it, its official website and its Wikipedia article.

Filled in after planning, only for the places the traveler sees (scheduled stops and swap suggestions), in
two small rounds that cost no quota:

1. Wikidata's API, once per 50 places with a Wikidata id: each one's English Wikipedia article and its one-line
   description. Alongside, Wikidata's query service, once per 100: each one's official website (P856).
2. Wikipedia, once per 20 of those articles: the article's opening sentences (plain text).

A place with no article (most restaurants and cafes) gets a paragraph built from its OpenStreetMap data
instead (`describe`): what kind of place it is, where, the cuisines it serves, what's inside it.
Lookups never raise; a place they miss keeps the built paragraph.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass
from typing import Iterable, Optional
from urllib.parse import quote, unquote

import httpx

from recommendation_system.places.cache import TTLCache
from recommendation_system.places.wikimedia import WIKIDATA_AT_ONCE, WIKIPEDIA_AT_ONCE, throttled_get
from recommendation_system.schemas import Day, Recommendation

logger = logging.getLogger(__name__)

SPARQL_URL = "https://query.wikidata.org/sparql"
WIKIDATA_API = "https://www.wikidata.org/w/api.php"
# The query service (only asked for websites) usually answers in about a second but is often overloaded: a place's
# website is left out past this, and asked for again next time.
SPARQL_TIMEOUT_S = 4.0
ENTITIES_BATCH = 50  # wbgetentities' limit
WIKIPEDIA_API = "https://en.wikipedia.org/w/api.php"
WIKIPEDIA_ARTICLE = "https://en.wikipedia.org/wiki/"
SPARQL_BATCH = 100
EXTRACT_BATCH = 20  # Wikipedia's limit for intro extracts per call
EXTRACT_SENTENCES = 4
CACHE_TTL_S = 7 * 24 * 3600
_cache: TTLCache["WikiDetails"] = TTLCache(CACHE_TTL_S, max_items=20_000)

# Wording for place types whose names don't read well as-is.
TYPE_WORDS = {
    "tourist_attraction": "landmark",
    "historical_landmark": "historic landmark",
    "observation_deck": "viewpoint",
    "art_gallery": "art gallery",
    "place_of_worship": "place of worship",
    "fast_food_restaurant": "fast-food restaurant",
    "ice_cream_shop": "ice cream shop",
    "night_club": "nightclub",
}
QID = re.compile(r"Q\d+")


@dataclass(frozen=True)
class WikiDetails:
    about: Optional[str] = None  # the article's opening sentences
    website: Optional[str] = None  # official website (Wikidata P856)
    wikipedia_url: Optional[str] = None
    description: Optional[str] = None  # Wikidata's one-line description


def type_words(place_type: Optional[str]) -> Optional[str]:
    """'catalan_restaurant' -> 'Catalan restaurant', 'tourist_attraction' -> 'landmark'."""
    if not place_type or place_type == "other" or "." in place_type:
        return None
    if place_type in TYPE_WORDS:
        return TYPE_WORDS[place_type]
    words = place_type.replace("_", " ")
    if words.endswith(" restaurant"):  # a cuisine: "catalan restaurant" -> "Catalan restaurant"
        return words[:1].upper() + words[1:]
    return words


def _article(phrase: str) -> str:
    return f"an {phrase}" if phrase[:1].lower() in "aeiou" else f"a {phrase}"


def _sentence(text: str) -> str:
    text = text.strip()
    if not text:
        return text
    text = text[:1].upper() + text[1:]
    return text if text[-1] in ".!?" else text + "."


def describe(name: str, primary_type: Optional[str], types: Iterable[str], town: Optional[str],
             summary: Optional[str], includes: Iterable[str] = ()) -> str:
    """A short paragraph on what a place is from its open data, for places Wikipedia doesn't cover:
    "A Catalan restaurant in Barcelona. Also serves tapas and seafood." """
    sentences: list[str] = []
    kind = type_words(primary_type)
    if summary:
        sentences.append(_sentence(summary))
    elif kind:
        sentences.append(_sentence(f"{_article(kind)}{f' in {town}' if town else ''}"))
    cuisines = [type_words(t) for t in types if t.endswith("_restaurant") and t != primary_type
                and t not in ("fast_food_restaurant",)]
    cuisines = [c.removesuffix(" restaurant").lower() for c in cuisines if c]
    if cuisines:
        listed = cuisines[0] if len(cuisines) == 1 else f"{', '.join(cuisines[:-1])} and {cuisines[-1]}"
        sentences.append(f"Also serves {listed} dishes.")
    inside = list(includes)
    if inside:
        listed = inside[0] if len(inside) == 1 else f"{', '.join(inside[:-1])} and {inside[-1]}"
        sentences.append(f"A visit here includes {listed}.")
    return " ".join(sentences) or f"{name}{f' in {town}' if town else ''}."


def article_url(title: str) -> str:
    return WIKIPEDIA_ARTICLE + quote(title.replace(" ", "_"))


class WikiDetailsClient:
    def __init__(self, http: httpx.AsyncClient, user_agent: str, timeout_s: float = 10.0) -> None:
        self._http = http
        self._headers = {"User-Agent": user_agent}
        self._timeout_s = timeout_s

    async def fetch(self, qids: Iterable[str]) -> dict[str, WikiDetails]:
        """Details for each Wikidata id (ids it couldn't find are left out). Never raises."""
        wanted = [q for q in dict.fromkeys(qids) if QID.fullmatch(q)]
        found: dict[str, WikiDetails] = {}
        missing: list[str] = []
        for qid in wanted:
            hit = _cache.get(qid)
            if hit is not None:
                found[qid] = hit
            else:
                missing.append(qid)
        if not missing:
            return found

        # Websites only come from the query service, which is often slow: asked alongside the rest, so the
        # article leads never wait for it.
        sites_task = asyncio.ensure_future(asyncio.gather(*(
            self._websites(missing[i:i + SPARQL_BATCH]) for i in range(0, len(missing), SPARQL_BATCH))))
        entities: dict[str, tuple[Optional[str], Optional[str]]] = {}
        for part in await asyncio.gather(*(self._entities(missing[i:i + ENTITIES_BATCH])
                                           for i in range(0, len(missing), ENTITIES_BATCH))):
            entities.update(part)
        titles = [title for title, _ in entities.values() if title]
        extracts: dict[str, str] = {}
        extracts_ok = True
        for part in await asyncio.gather(*(self._extracts(titles[i:i + EXTRACT_BATCH])
                                           for i in range(0, len(titles), EXTRACT_BATCH))):
            if part is None:
                extracts_ok = False
            else:
                extracts.update(part)
        sites: dict[str, Optional[str]] = {}
        sites_ok = True
        for part in await sites_task:
            if part is None:
                sites_ok = False
            else:
                sites.update(part)

        for qid in missing:
            title, description = entities.get(qid, (None, None))
            details = WikiDetails(
                about=extracts.get(title) if title else None,
                website=sites.get(qid),
                wikipedia_url=article_url(title) if title else None,
                description=description,
            )
            if qid in entities and sites_ok and extracts_ok:  # a failed lookup isn't cached: the next plan retries
                _cache.put(qid, details)
            found[qid] = details
        return found

    async def _websites(self, qids: list[str]) -> Optional[dict[str, Optional[str]]]:
        """Each place's official website (Wikidata P856) by Wikidata id; None if the query service failed."""
        values = " ".join(f"wd:{q}" for q in qids)
        query = f"""
            SELECT ?item ?site WHERE {{
              VALUES ?item {{ {values} }}
              ?item wdt:P856 ?site
            }}"""
        try:
            res = await self._http.post(SPARQL_URL, data={"query": query},
                                        timeout=min(self._timeout_s, SPARQL_TIMEOUT_S),
                                        headers={**self._headers, "Accept": "application/sparql-results+json"})
            res.raise_for_status()
            rows = res.json()["results"]["bindings"]
        except Exception as exc:  # any failure (network, a malformed body): no websites this time
            logger.warning("Wikidata websites lookup failed: %r", exc)
            return None
        out: dict[str, Optional[str]] = {q: None for q in qids}
        for row in rows:
            qid = row["item"]["value"].rsplit("/", 1)[-1]
            out[qid] = out.get(qid) or (row.get("site") or {}).get("value")
        return out

    async def _entities(self, qids: list[str]) -> dict[str, tuple[Optional[str], Optional[str]]]:
        """(English Wikipedia title, English description) by Wikidata id, from Wikidata's API (fast, unlike its
        query service); ids it couldn't look up are left out."""
        try:
            res = await throttled_get(self._http, WIKIDATA_API, "wikidata", WIKIDATA_AT_ONCE,
                                      timeout=self._timeout_s, headers=self._headers, params={
                "action": "wbgetentities", "format": "json", "ids": "|".join(qids),
                "props": "sitelinks|descriptions", "sitefilter": "enwiki", "languages": "en",
            })
            res.raise_for_status()
            entities = res.json().get("entities") or {}
        except Exception as exc:  # any failure (network, a malformed body) leaves the built paragraph
            logger.warning("Wikidata details lookup failed: %r", exc)
            return {}
        out: dict[str, tuple[Optional[str], Optional[str]]] = {}
        for qid in qids:
            entity = entities.get(qid)
            if entity is None:
                continue
            title = ((entity.get("sitelinks") or {}).get("enwiki") or {}).get("title")
            description = ((entity.get("descriptions") or {}).get("en") or {}).get("value")
            out[qid] = (title, description)
        return out

    async def _extracts(self, titles: list[str]) -> Optional[dict[str, str]]:
        """The opening sentences of each article, by title; None if Wikipedia failed."""
        try:
            res = await throttled_get(self._http, WIKIPEDIA_API, "wikipedia", WIKIPEDIA_AT_ONCE,
                                      timeout=self._timeout_s, headers=self._headers, params={
                "action": "query", "format": "json", "formatversion": 2, "prop": "extracts", "exintro": 1,
                "explaintext": 1, "exsentences": EXTRACT_SENTENCES, "exlimit": EXTRACT_BATCH,
                "titles": "|".join(titles),
            })
            res.raise_for_status()
            data = res.json().get("query") or {}
        except Exception as exc:
            logger.warning("Wikipedia extracts lookup failed: %r", exc)
            return None
        renamed = {n["to"]: n["from"] for n in data.get("normalized") or []}
        out: dict[str, str] = {}
        for page in data.get("pages") or []:
            extract = " ".join((page.get("extract") or "").split())
            if extract:
                title = page.get("title", "")
                out[renamed.get(title, title)] = extract
        return out


def _qid(place_id: Optional[str], wikidata: Optional[str]) -> Optional[str]:
    if wikidata:
        return wikidata
    return place_id[3:] if place_id and place_id.startswith("wd_") else None


async def fill_plan_details(days: list[Day], recommendations: list[Recommendation], client: WikiDetailsClient) -> None:
    """Fill in `about`, `website` and `wikipedia_url` (and, for plans saved before activities carried them,
    the place facts) on every planned activity and every scheduled or suggested place, in place."""
    by_id = {r.place_id: r for r in recommendations}
    shown = [r for r in recommendations if r.status in ("scheduled", "suggested")]
    activities = [a for d in days for a in d.activities if a.place_id]

    for act in activities:
        rec = by_id.get(act.place_id or "")
        if rec is None:
            continue
        act.types = act.types or list(rec.types)
        act.primary_type = act.primary_type or rec.primary_type
        act.address = act.address or rec.address
        act.website = act.website or rec.website
        act.phone = act.phone or rec.phone
        if not act.opening_hours and rec.opening_hours:
            act.opening_hours, act.hours_source = rec.opening_hours, rec.hours_source
        act.summary = act.summary or rec.summary

    qids = [q for q in ([_qid(r.place_id, r.wikidata) for r in shown]
                        + [_qid(a.place_id, None) for a in activities]) if q]
    wiki = await client.fetch(qids) if qids else {}

    for rec in shown:
        info = wiki.get(_qid(rec.place_id, rec.wikidata) or "") or WikiDetails()
        rec.summary = rec.summary or info.description
        rec.website = rec.website or info.website
        rec.wikipedia_url = rec.wikipedia_url or info.wikipedia_url
        rec.about = rec.about or info.about or describe(rec.name, rec.primary_type, rec.types, rec.town, rec.summary,
                                                         rec.includes)
    for act in activities:
        rec = by_id.get(act.place_id or "")
        info = wiki.get(_qid(act.place_id, rec.wikidata if rec else None) or "") or WikiDetails()
        act.summary = act.summary or info.description
        act.website = act.website or info.website
        act.wikipedia_url = act.wikipedia_url or info.wikipedia_url
        act.about = act.about or info.about or describe(act.name, act.primary_type, act.types,
                                                         rec.town if rec else None, act.summary,
                                                         rec.includes if rec else ())
