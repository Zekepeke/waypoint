"""Building the guessing game's place pool (gamePlaces, see app/repositories/game.py) from open data.

For each city in a curated worldwide list (game_pool_cities.CITIES):
1. Its famous places: the same Wikipedia landmark search a trip's search uses (PlacesClient.search_landmarks; free),
   kept when covered by at least `min_notability` Wikipedia editions, of a kind a trip visits (not a restaurant,
   cafe or hotel), with a free lead photo that is a photo (not a map, logo or plan). The most famous first, at most
   `per_city` a city and `per_category` of one kind, so a city isn't all churches.
2. The photo's direct link (upload.wikimedia.org, which the photo proxy accepts) and its author and license for the
   credit its CC license requires, from Commons.
3. A summary: the English article's opening sentences, else Wikidata's one-line description.
4. A Mapillary 360° image within 100 m, for the street view (needs MAPILLARY_ACCESS_TOKEN). Rounds open on it,
   so a place without one is left out.
5. The city's verified area id (cityPlaceId), so a trip to it needs no lookup: from the list when given there, else
   the autocomplete option with the city's name in its country (one place lookup per city).

A place's `rand` comes from its id (crc32), so seeding again doesn't reshuffle the pool. Places found from two cities
(radii overlapping) are kept once, under the first city.

Free except the city lookups (one autocomplete per city without a place id in the list, which can spend Geoapify
credits) and Mapillary (free with a token). Wikimedia asks for a descriptive User-Agent, which the clients send.
"""

from __future__ import annotations

import asyncio
import logging
import math
import re
import zlib
from collections import Counter
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Any, Optional

import httpx
from google.cloud.firestore import Client as FirestoreClient

from app.errors import PlacesUnavailable
from app.repositories import game as repo
from app.services.game import normalize_city
from app.services.game_pool_cities import PoolCity
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.places import PlacesClient
from recommendation_system.places.details import WikiDetailsClient, type_words
from recommendation_system.places.photos import MAPILLARY_IMAGES, PHOTO_EXTENSIONS, UNHELPFUL_WORDS, PlacePhoto
from recommendation_system.places.wikimedia import (
    COMMONS_API,
    COMMONS_AT_ONCE,
    IMAGEINFO_BATCH,
    commons_file_name,
    throttled_get,
)

logger = logging.getLogger(__name__)

MIN_NOTABILITY = 20  # Wikipedia editions covering a place: famous enough to be worth guessing
PER_CITY = 8
PER_CATEGORY = 3
# Kinds of places a trip doesn't visit as sights: a famous restaurant is a meal, a hotel a bed.
EXCLUDED_CATEGORIES = frozenset({"restaurant", "cafe", "lodging", "other"})
PHOTO_WIDTH = 1280
SUMMARY_MAX = 420
STREET_VIEW_RADIUS_M = 100  # with moving off, a view further out shows less of the place
MAPILLARY_ATTEMPTS = 3
CANDIDATE_FACTOR = 3  # candidates per place a city holds: about half of famous places have no 360° view
WRITE_BATCH = 400

# Licenses a pool photo may have: Commons' free ones. Anything else (a fair-use upload) is left out.
FREE_LICENSE = re.compile(r"^(cc|public domain|pd|cc0|attribution|gfdl|no restrictions)", re.IGNORECASE)

PhotoLookup = Callable[[list[str]], Awaitable[dict[str, PlacePhoto]]]  # Commons file names -> photo and credit
DetailsLookup = Callable[[list[str]], Awaitable[dict[str, str]]]  # Wikidata ids -> summary
StreetViewLookup = Callable[[LatLng], Awaitable[Optional[str]]]  # a point -> a Mapillary 360° image id


@dataclass
class SeedReport:
    places: dict[str, int] = field(default_factory=dict)  # per city
    left_out: Counter[str] = field(default_factory=Counter)  # why candidates were left out
    unresolved_cities: list[str] = field(default_factory=list)  # no cityPlaceId: add one to the list
    failed_cities: list[str] = field(default_factory=list)  # their landmark search failed: run again later


def pool_rand(place_id: str) -> float:
    """Where the place sits in the pool's random order: stable for its id, uniform over [0, 1)."""
    return zlib.crc32(place_id.encode()) / 2**32


def usable_file(file_name: Optional[str]) -> bool:
    """A photo file (not an SVG map or diagram) whose name doesn't say it's a map, logo, plan or sign."""
    if not file_name or not file_name.lower().endswith(PHOTO_EXTENSIONS):
        return False
    words = set(re.sub(r"[^a-z0-9]+", " ", file_name.lower()).split())
    return not words & (UNHELPFUL_WORDS | {"locator", "location", "diagram", "flag", "coat", "seal", "emblem"})


def type_label(primary_type: Optional[str]) -> str:
    words = type_words(primary_type) or "landmark"
    return words[:1].upper() + words[1:]


# A lead's asides on how to say the name or what it is in another language: "( EYE-fəl; French: Tour Eiffel [tuʁ]
# )", "(Japanese: 清水寺; lit. 'Pure Water Monastery')", "(二条城, Nijō-jō)". Pronunciations in [] go first (they can
# hold parentheses of their own); then asides with a language label or another script. Plain-word asides stay.
PRONUNCIATION = re.compile(r"\s*\[[^\]]*\]")
OTHER_SCRIPT = "\u0370-\u03ff\u0400-\u04ff\u0590-\u08ff\u0900-\u0dff\u0e00-\u0eff\u1100-\u11ff\u3000-\u9fff\uac00-\ud7af"
ASIDE = re.compile(r"\s*\((?=[^()]*(?:;|:|\blit\.|pronunciation|[" + OTHER_SCRIPT + r"]))[^()]*\)")


def drop_asides(text: str) -> str:
    text = ASIDE.sub("", PRONUNCIATION.sub("", text))
    return re.sub(r"\s+([,.;])", r"\1", text)


def short_summary(about: Optional[str], description: Optional[str], label: str, city: str) -> str:
    """The article's first sentences up to SUMMARY_MAX, else Wikidata's description, else what kind of place it is."""
    about = drop_asides(about) if about else about
    if about:
        text = ""
        for sentence in re.split(r"(?<=[.!?])\s+", about.strip()):
            if text and len(text) + 1 + len(sentence) > SUMMARY_MAX:
                break
            text = f"{text} {sentence}".strip()
        if len(text) > SUMMARY_MAX:
            text = text[: SUMMARY_MAX - 1].rsplit(" ", 1)[0] + "…"
        if text:
            return text
    if description:
        description = description.strip()
        return description[:1].upper() + description[1:] + ("" if description.endswith(".") else ".")
    return f"{label} in {city}."


def choose_landmarks(
    found: list[Place], config: RecommenderConfig, report: SeedReport, *, min_notability: int = MIN_NOTABILITY,
    per_city: int = PER_CITY, per_category: int = PER_CATEGORY,
) -> list[tuple[Place, str]]:
    """The city's places worth a round, with their category, most famous first."""
    chosen: list[tuple[Place, str]] = []
    kinds: Counter[str] = Counter()
    for place in sorted(found, key=lambda p: -p.notability):
        category = config.category_of(place.primary_type, place.types)
        if not place.wikidata:
            report.left_out["no Wikidata item"] += 1
        elif place.notability < min_notability:
            report.left_out["not famous enough"] += 1
        elif category in EXCLUDED_CATEGORIES:
            report.left_out[f"a {category}, not a sight"] += 1
        elif not usable_file(commons_file_name(place.image_url)):
            report.left_out["no usable photo"] += 1
        elif kinds[category] >= per_category:
            report.left_out["enough of that kind in the city"] += 1
        elif len(chosen) < per_city:
            chosen.append((place, category))
            kinds[category] += 1
    return chosen


def pool_doc(place: Place, category: str, city: PoolCity, photo: PlacePhoto, summary: str,
             street_view_id: Optional[str], city_place_id: Optional[str]) -> dict[str, Any]:
    name = place.name
    for suffix in (city.name, *city.aliases):  # Wikipedia's "Copacabana, Rio de Janeiro": the city is the guess
        name = name.removesuffix(f", {suffix}")
    return {
        "name": name,
        "summary": summary,
        "type": type_label(place.primary_type),
        "category": category,
        "city": city.name,
        "cityAliases": list(city.aliases),
        "cityPlaceId": city_place_id,
        "country": city.country,
        "lat": place.location.lat,
        "lng": place.location.lng,
        "photoUrl": photo.url,
        "photoCredit": photo.credit,
        "photoCreditUrl": photo.credit_url,
        "streetViewImageId": street_view_id,
        "notability": place.notability,
        "rand": pool_rand(place.id),
    }


def city_option_matches(name: str, description: str, city: PoolCity) -> bool:
    names = {normalize_city(n) for n in (city.name, *city.aliases)}
    countries = {normalize_city(c) for c in (city.country, *city.country_names)}
    return normalize_city(name) in names and any(c in normalize_city(description) for c in countries)


async def resolve_city_id(client: PlacesClient, city: PoolCity) -> Optional[str]:
    if city.place_id:
        return city.place_id
    try:
        options = await client.autocomplete(city.name)
    except PlacesUnavailable:
        return None
    return next((o.place_id for o in options if city_option_matches(o.name, o.description, city)), None)


async def build_pool(
    cities: list[PoolCity], client: PlacesClient, config: RecommenderConfig, photos: PhotoLookup,
    details: DetailsLookup, street_view: StreetViewLookup, *, min_notability: int = MIN_NOTABILITY,
    per_city: int = PER_CITY, per_category: int = PER_CATEGORY,
) -> tuple[dict[str, dict[str, Any]], SeedReport]:
    """Pool docs by place id, and what happened. Only places with a 360° street view get in, so each city's
    candidates are CANDIDATE_FACTOR times what it can hold: many famous places have none nearby. A city whose search
    fails is reported, not fatal."""
    report = SeedReport()
    docs: dict[str, dict[str, Any]] = {}
    for city in cities:
        try:
            found = await client.search_landmarks(LatLng(city.lat, city.lng), city.radius_km)
        except Exception as exc:  # one city's failure (a timeout, a 429) shouldn't lose the rest
            logger.warning("Landmark search failed for %s: %r", city.name, exc)
            report.failed_cities.append(city.name)
            continue
        chosen = [(p, c) for p, c in choose_landmarks(
            found, config, report, min_notability=min_notability, per_city=per_city * CANDIDATE_FACTOR,
            per_category=per_category * CANDIDATE_FACTOR) if p.id not in docs]
        if not chosen:
            report.places[city.name] = 0
            continue
        files = {p.id: commons_file_name(p.image_url) or "" for p, _ in chosen}
        found_photos, summaries, city_id, (streets, street_failed) = await asyncio.gather(
            photos(list(files.values())), details([p.wikidata or "" for p, _ in chosen]), resolve_city_id(client, city),
            find_street_views({p.id: {"lat": p.location.lat, "lng": p.location.lng} for p, _ in chosen}, street_view))
        if city_id is None:
            report.unresolved_cities.append(city.name)
        kinds: Counter[str] = Counter()
        kept = 0
        for place, category in chosen:  # most famous first
            if kept >= per_city:
                break
            photo = found_photos.get(files[place.id])
            street = streets.get(place.id)
            if photo is None:
                report.left_out["photo not on Commons or not free"] += 1
            elif place.id in street_failed:
                report.left_out["street view lookup failed (run the city again)"] += 1
            elif street is None:
                report.left_out["no 360° street view nearby"] += 1
            elif kinds[category] >= per_category:
                report.left_out["enough of that kind in the city"] += 1
            else:
                label = type_label(place.primary_type)
                summary = short_summary(summaries.get(place.wikidata or ""), place.summary, label, city.name)
                docs[place.id] = pool_doc(place, category, city, photo, summary, street, city_id)
                kinds[category] += 1
                kept += 1
        report.places[city.name] = kept
    return docs, report


# ---- the real lookups ----


def commons_photos(http: httpx.AsyncClient, user_agent: str) -> PhotoLookup:
    """Direct links (PHOTO_WIDTH wide) and credits for Commons files, 50 per call, two calls at a time."""

    async def lookup(file_names: list[str]) -> dict[str, PlacePhoto]:
        titles = list(dict.fromkeys(f"File:{n}" for n in file_names if n))
        found: dict[str, PlacePhoto] = {}
        for i in range(0, len(titles), IMAGEINFO_BATCH):
            res = await throttled_get(http, COMMONS_API, "commons", COMMONS_AT_ONCE, headers={"User-Agent": user_agent},
                                      timeout=15.0, params={
                "action": "query", "format": "json", "formatversion": 2, "titles": "|".join(titles[i:i + IMAGEINFO_BATCH]),
                "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": PHOTO_WIDTH,
                "iiextmetadatafilter": "Artist|LicenseShortName",
            })
            res.raise_for_status()
            data = res.json().get("query") or {}
            renamed = {n["to"]: n["from"] for n in data.get("normalized") or []}
            for page in data.get("pages") or []:
                info = (page.get("imageinfo") or [{}])[0]
                meta = info.get("extmetadata") or {}
                license_name = str((meta.get("LicenseShortName") or {}).get("value") or "").strip()
                if not info.get("thumburl") or not FREE_LICENSE.match(license_name):
                    continue
                artist = re.sub(r"<[^>]+>", "", str((meta.get("Artist") or {}).get("value") or "")).strip()[:60]
                credit = " · ".join(p for p in (artist, license_name, "Wikimedia Commons") if p)
                title = renamed.get(page.get("title", ""), page.get("title", ""))
                found[title.removeprefix("File:")] = PlacePhoto(
                    str(info["thumburl"]), "wikimedia", credit, str(info.get("descriptionurl") or info["thumburl"]))
        return found

    return lookup


def wiki_summaries(http: httpx.AsyncClient, user_agent: str) -> DetailsLookup:
    client = WikiDetailsClient(http, user_agent, timeout_s=20.0)

    async def lookup(qids: list[str]) -> dict[str, str]:
        found = await client.fetch([q for q in qids if q])
        return {q: d.about for q, d in found.items() if d.about}

    return lookup


def mapillary_panoramas(http: httpx.AsyncClient, token: str, radius_m: float = STREET_VIEW_RADIUS_M
                        ) -> StreetViewLookup:
    """The nearest Mapillary 360° image within `radius_m` of the place, if any. Searched by bounding box: Mapillary's
    lat/lng/radius search ignores is_pano, so its first page near a famous place is all flat photos."""

    async def lookup(point: LatLng) -> Optional[str]:
        dlat = radius_m / 111_320
        dlng = radius_m / (111_320 * max(0.01, math.cos(math.radians(point.lat))))
        bbox = f"{point.lng - dlng:.6f},{point.lat - dlat:.6f},{point.lng + dlng:.6f},{point.lat + dlat:.6f}"
        res: Optional[httpx.Response] = None
        for attempt in range(MAPILLARY_ATTEMPTS):  # busy areas time out or 500 now and then
            try:
                res = await http.get(MAPILLARY_IMAGES, timeout=15.0, params={
                    "access_token": token, "bbox": bbox, "is_pano": "true", "limit": 20,
                    "fields": "id,computed_geometry,geometry,is_pano"})
                res.raise_for_status()
                break
            except httpx.HTTPError as exc:
                res = None
                # Never the exception itself: its message holds the URL, token and all.
                status = exc.response.status_code if isinstance(exc, httpx.HTTPStatusError) else type(exc).__name__
                if attempt + 1 == MAPILLARY_ATTEMPTS:
                    logger.warning("Mapillary lookup failed near %s (%s)", point, status)
                    raise StreetViewLookupFailed(str(status)) from None
                await asyncio.sleep(1.5 * (attempt + 1))
        assert res is not None
        best: Optional[tuple[float, str]] = None
        for image in res.json().get("data") or []:
            coords = ((image.get("computed_geometry") or image.get("geometry") or {}).get("coordinates")) or []
            if not image.get("is_pano") or len(coords) < 2:
                continue
            km = geo.haversine_km(LatLng(float(coords[1]), float(coords[0])), point)
            if km * 1000 <= radius_m and (best is None or km < best[0]):  # the box's corners reach past the radius
                best = (km, str(image["id"]))
        return best[1] if best else None

    return lookup


class StreetViewLookupFailed(Exception):
    """Mapillary didn't answer (after retries): not the same as there being no 360° image."""


async def find_street_views(docs: dict[str, dict[str, Any]], street_view: StreetViewLookup, at_once: int = 4
                            ) -> tuple[dict[str, Optional[str]], set[str]]:
    """A 360° image id (or None, there is none) for each pool doc by its lat/lng, and the ids whose lookup failed
    (left out of the first)."""
    gate = asyncio.Semaphore(at_once)
    failed: set[str] = set()

    async def one(place_id: str, doc: dict[str, Any]) -> Optional[str]:
        async with gate:
            try:
                return await street_view(LatLng(float(doc["lat"]), float(doc["lng"])))
            except StreetViewLookupFailed:
                failed.add(place_id)
                return None

    found = await asyncio.gather(*(one(i, d) for i, d in docs.items()))
    return {i: f for i, f in zip(docs, found) if i not in failed}, failed


def read_pool(db: FirestoreClient) -> dict[str, dict[str, Any]]:
    return {s.id: s.to_dict() or {} for s in db.collection(repo.GAME_PLACES).stream()}


def refresh_street_views(db: FirestoreClient, found: dict[str, Optional[str]]) -> tuple[int, int]:
    """Write each place's streetViewImageId, leaving the rest of its doc, and delete the places without one (rounds
    open on the street view): their open rounds end and they leave suitcases. Places not in `found` (their lookup
    failed) are left as they are. Returns (updated, deleted)."""
    col = db.collection(repo.GAME_PLACES)
    items = list(found.items())
    for i in range(0, len(items), WRITE_BATCH):
        batch = db.batch()
        for place_id, image_id in items[i:i + WRITE_BATCH]:
            if image_id:
                batch.update(col.document(place_id), {"streetViewImageId": image_id})
            else:
                batch.delete(col.document(place_id))
        batch.commit()
    with_view = sum(1 for v in found.values() if v)
    return with_view, len(items) - with_view


# ---- writing ----


def write_pool(db: FirestoreClient, docs: dict[str, dict[str, Any]], prune: bool = False) -> tuple[int, int]:
    """Write the docs (replacing what each place had). With prune, delete pool places not among them: their open
    rounds end (GAME_ROUND_NOT_FOUND) and they leave suitcases. Returns (written, deleted)."""
    col = db.collection(repo.GAME_PLACES)
    items = list(docs.items())
    for i in range(0, len(items), WRITE_BATCH):
        batch = db.batch()
        for place_id, doc in items[i:i + WRITE_BATCH]:
            batch.set(col.document(place_id), doc)
        batch.commit()
    deleted = 0
    if prune:
        stale = [s.reference for s in col.select([]).stream() if s.id not in docs]
        for i in range(0, len(stale), WRITE_BATCH):
            batch = db.batch()
            for ref in stale[i:i + WRITE_BATCH]:
                batch.delete(ref)
            batch.commit()
        deleted = len(stale)
    return len(items), deleted
