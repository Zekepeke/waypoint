"""A real photo of a specific place, for the cards in the plan. Free sources only, both asked at once:

1. Wikimedia Commons: geotagged photos within commons_radius_m whose file name names the place
   ("File:Barcelona - El Xampanyet.jpg"). No key. Proximity alone is never enough: the nearest Commons photo
   to a small restaurant is as likely to be of a drum machine as of the restaurant.
2. Mapillary: crowdsourced street-level photos taken within 50 m with the camera facing the place, so the
   picture shows its street front. Free, needs MAPILLARY_ACCESS_TOKEN (skipped without it).

A Commons photo that names the place wins over a street-level one. With neither, the caller shows a map of the
exact spot instead (frontend/src/components/PlaceImage.tsx), so every place still gets an accurate image.
Places already carrying a Wikidata/Wikipedia image never get here. Both sources are CC BY-SA: every photo comes
with the credit and link its license requires.

Wikimedia throttles bursts (HTTP 429), and a plan has dozens of cards: Commons gets at most COMMONS_CONCURRENCY
requests at a time from this process, a throttled or failed lookup is reported as "no photo for now" without
being remembered, and a found Commons photo is kept for a week (they don't change); everything else for a few
hours (Mapillary's links are signed and expire).
"""

from __future__ import annotations

import asyncio
import html
import logging
import math
import re
import unicodedata
from dataclasses import dataclass
from typing import Any, Optional

import httpx

from recommendation_system import geo
from recommendation_system.domain import LatLng
from recommendation_system.places.cache import TTLCache

logger = logging.getLogger(__name__)

COMMONS_API = "https://commons.wikimedia.org/w/api.php"
MAPILLARY_IMAGES = "https://graph.mapillary.com/images"

COMMONS_RADIUS_M = 150  # a named photo of the place is usually taken from across the street or the square
MAPILLARY_RADIUS_M = 50  # the API's maximum
FACING_DEG = 50  # how far off pointing at the place a street-level camera may be
TIMEOUT_S = 4.0
COMMONS_CONCURRENCY = 3
THUMB_WIDTH = 640
PHOTO_EXTENSIONS = (".jpg", ".jpeg", ".png", ".webp")
# Words that say nothing about which place it is ("Bar del Pla" is about "pla").
GENERIC_WORDS = {"the", "and", "del", "de", "la", "el", "les", "los", "las", "le", "di", "da", "of", "bar",
                 "cafe", "restaurant", "restaurante", "museum", "museu", "museo", "park", "parc",
                 "parque", "hotel", "church", "iglesia", "san", "sant", "santa", "saint", "st", "y", "i", "et", "a"}
# Photos of the place's paperwork rather than the place.
UNHELPFUL_WORDS = {"menu", "logo", "map", "plan", "receipt", "ticket", "sign", "signage", "plaque", "label"}

# A few hours: Mapillary's image links are signed and expire, and photos are rarely added to a place.
# Values are 1-tuples so "looked, no photo" (None inside) is remembered too.
_cache: TTLCache[tuple[Optional["PlacePhoto"]]] = TTLCache(6 * 3600, max_items=20_000)
_commons_found: TTLCache["PlacePhoto"] = TTLCache(7 * 24 * 3600, max_items=20_000)
_commons_limit: Optional[asyncio.Semaphore] = None


def _commons_slot() -> asyncio.Semaphore:
    global _commons_limit
    if _commons_limit is None:
        _commons_limit = asyncio.Semaphore(COMMONS_CONCURRENCY)
    return _commons_limit


@dataclass(frozen=True)
class PlacePhoto:
    url: str
    source: str  # "wikimedia" | "mapillary"
    credit: str  # what its CC BY-SA license requires shown with it
    credit_url: str


def _words(text: str) -> list[str]:
    ascii_text = unicodedata.normalize("NFKD", text.lower()).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", " ", ascii_text).split()


def name_words(name: str) -> list[str]:
    """The words of a place's name that identify it."""
    return [w for w in _words(name) if len(w) > 2 and w not in GENERIC_WORDS]


def _strip_html(value: str) -> str:
    return html.unescape(re.sub(r"<[^>]+>", "", value)).strip()


def bearing_deg(a: LatLng, b: LatLng) -> float:
    """Compass bearing from a to b, 0 = north, clockwise."""
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlng = math.radians(b.lng - a.lng)
    x = math.sin(dlng) * math.cos(lat2)
    y = math.cos(lat1) * math.sin(lat2) - math.sin(lat1) * math.cos(lat2) * math.cos(dlng)
    return (math.degrees(math.atan2(x, y)) + 360) % 360


def _angle_between(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def pick_commons(pages: list[dict[str, Any]], name: str) -> Optional[PlacePhoto]:
    """The first geotagged photo whose file name has every identifying word of the place's name, skipping
    menus and logos when there's anything else."""
    wanted = name_words(name)
    if not wanted:
        return None
    candidates = []
    for page in sorted(pages, key=lambda p: p.get("index", 0)):
        title = str(page.get("title") or "")
        info = (page.get("imageinfo") or [{}])[0]
        thumb = info.get("thumburl") or info.get("url")
        if not thumb or not title.lower().endswith(PHOTO_EXTENSIONS):
            continue
        words = set(_words(title))
        if not all(w in words for w in wanted):
            continue
        meta = info.get("extmetadata") or {}
        artist = _strip_html(str((meta.get("Artist") or {}).get("value") or ""))[:60]
        license_name = str((meta.get("LicenseShortName") or {}).get("value") or "").strip()
        credit = " · ".join(p for p in (artist, license_name, "Wikimedia Commons") if p)
        candidates.append((bool(words & UNHELPFUL_WORDS),
                           PlacePhoto(str(thumb), "wikimedia", credit, str(info.get("descriptionurl") or thumb))))
    candidates.sort(key=lambda c: c[0])  # stable: Commons' own order otherwise
    return candidates[0][1] if candidates else None


def pick_mapillary(images: list[dict[str, Any]], place: LatLng) -> Optional[PlacePhoto]:
    """The street-level photo that best shows the place: a regular (not 360°) photo whose camera points at it,
    nearest first, newest on ties. Right next to the place (under 10 m), any direction will do."""
    best: Optional[tuple[tuple[float, float], PlacePhoto]] = None
    for image in images:
        coords = ((image.get("computed_geometry") or image.get("geometry") or {}).get("coordinates")) or []
        thumb = image.get("thumb_1024_url")
        if image.get("is_pano") or len(coords) < 2 or not thumb:
            continue
        spot = LatLng(float(coords[1]), float(coords[0]))
        distance_m = geo.haversine_km(spot, place) * 1000
        compass = image.get("computed_compass_angle", image.get("compass_angle"))
        if distance_m >= 10:
            if compass is None or _angle_between(float(compass), bearing_deg(spot, place)) > FACING_DEG:
                continue
        username = str((image.get("creator") or {}).get("username") or "").strip()
        credit = " · ".join(p for p in (f"@{username}" if username else "", "CC BY-SA", "Mapillary") if p)
        photo = PlacePhoto(str(thumb), "mapillary", credit, f"https://www.mapillary.com/app/?pKey={image.get('id')}")
        key = (distance_m, -float(image.get("captured_at") or 0))
        if best is None or key < best[0]:
            best = (key, photo)
    return best[1] if best else None


class PlacePhotoFinder:
    def __init__(self, http: httpx.AsyncClient, user_agent: str, mapillary_token: Optional[str]) -> None:
        self._http = http
        self._headers = {"User-Agent": user_agent}
        self._mapillary_token = mapillary_token

    async def find(self, name: str, location: LatLng) -> Optional[PlacePhoto]:
        return (await self.find_settled(name, location))[0]

    async def find_settled(self, name: str, location: LatLng) -> tuple[Optional[PlacePhoto], bool]:
        """The photo (None: none) and whether that's settled: False when a source failed (a 429, a timeout) and
        found nothing else, so asking again later may find one."""
        key = (" ".join(_words(name)), round(location.lat, 4), round(location.lng, 4))
        if (found := _commons_found.get(key)) is not None:
            return found, True
        cached = _cache.get(key)
        if cached is not None:
            return cached[0], True
        commons, street = await asyncio.gather(self._commons(name, location), self._mapillary(location),
                                               return_exceptions=True)
        photo = next((p for p in (commons, street) if isinstance(p, PlacePhoto)), None)
        for failure in (commons, street):
            if isinstance(failure, Exception):
                logger.warning("Place photo lookup failed for %r: %r", name, failure)
        if isinstance(commons, PlacePhoto):
            _commons_found.put(key, commons)
            return commons, True
        failed = any(isinstance(r, Exception) for r in (commons, street))
        if not failed:  # don't remember a transient failure
            _cache.put(key, (photo,))
        return photo, photo is not None or not failed

    async def _commons(self, name: str, location: LatLng) -> Optional[PlacePhoto]:
        if not name_words(name):
            return None
        async with _commons_slot():
            res = await self._commons_get(location)
        res.raise_for_status()  # a 429 (throttled) is a failure: not remembered, tried again next time
        pages = list(((res.json().get("query") or {}).get("pages") or {}).values())
        return pick_commons(pages, name)

    async def _commons_get(self, location: LatLng) -> httpx.Response:
        return await self._http.get(COMMONS_API, headers=self._headers, timeout=TIMEOUT_S, params={
            "action": "query", "format": "json", "generator": "geosearch",
            "ggscoord": f"{location.lat}|{location.lng}", "ggsradius": COMMONS_RADIUS_M, "ggsnamespace": 6,
            "ggslimit": 50, "prop": "imageinfo", "iiprop": "url|extmetadata", "iiurlwidth": THUMB_WIDTH,
            "iiextmetadatafilter": "Artist|LicenseShortName",
        })

    async def _mapillary(self, location: LatLng) -> Optional[PlacePhoto]:
        if not self._mapillary_token:
            return None
        res = await self._http.get(MAPILLARY_IMAGES, timeout=TIMEOUT_S, params={
            "access_token": self._mapillary_token, "lat": location.lat, "lng": location.lng,
            "radius": MAPILLARY_RADIUS_M, "limit": 50,
            "fields": "id,thumb_1024_url,computed_geometry,computed_compass_angle,compass_angle,is_pano,"
                      "captured_at,creator",
        })
        res.raise_for_status()
        return pick_mapillary(list(res.json().get("data") or []), location)


def clear_cache() -> None:
    _cache.clear()
    _commons_found.clear()
