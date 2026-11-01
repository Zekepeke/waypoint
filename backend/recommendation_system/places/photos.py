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
UNSPLASH_SEARCH_API = "https://api.unsplash.com/search/photos"
PEXELS_SEARCH_API = "https://api.pexels.com/v1/search"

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

# Terms that identify non-scenic images, portraits, people, closeups, and everyday objects
EXCLUDED_PHOTO_REGEX = re.compile(
    r"\b("
    r"person|people|portrait|portraits|selfie|selfies|woman|women|man|men|girl|girls|"
    r"boy|boys|child|children|kid|kids|baby|babies|model|models|face|faces|crowd|crowds|"
    r"tourists?(?!\s+attractions?)|pedestrian|pedestrians|bystander|bystanders|"
    r"bikini|swimwear|swimsuit|posing|swimming|eating|drinking|self-portrait|"
    r"food|meal|coffee|cup|dish|plate|croissant|snack|dessert|lunch|dinner|breakfast|"
    r"drink|drinks|beverage|cocktail|beer|wine|"
    r"laptop|computer|phone|smartphone|desk|office|workspace|"
    r"pet|pets|dog|dogs|cat|cats|puppy|kitten|"
    r"bedroom|bed|couch|sofa|interior design|living room"
    r")\b",
    re.IGNORECASE,
)

EXCLUDED_TOPICS = {
    "people",
    "portraits",
    "fashion-beauty",
    "food-drink",
    "athletics",
    "animals",
    "interiors",
}

# Terms that identify destination cities, cityscapes, landscapes, nature, outdoors, tourist attractions, and scenic vistas
SCENIC_PHOTO_REGEX = re.compile(
    r"\b("
    r"tourist\s+attractions?|attractions?|outdoors?|nature|natural|"
    r"city|cityscape|skyline|landscape|scenic|landmark|architecture|"
    r"building|buildings|aerial|panorama|panoramic|view|vista|overlook|"
    r"mountain|mountains|coast|coastline|beach|ocean|sea|shore|shoreline|"
    r"lake|river|bay|harbor|island|valley|canyon|forest|woods|park|hills|"
    r"sunset|sunrise|dusk|dawn|nightscape|lights|tower|bridge|palace|castle|"
    r"street|monument|fountain|square|plaza|town|waterfront|water|cliff|peaks"
    r")\b",
    re.IGNORECASE,
)

SCENIC_TOPICS = {
    "nature",
    "outdoors",
    "travel",
    "wallpapers",
    "architecture-interior",
    "street-photography",
}


def evaluate_scenic_photo(
    title_or_desc: str,
    tags: Optional[list[str]] = None,
    topics: Optional[list[str]] = None,
    style: Optional[str] = None,
) -> tuple[bool, int]:
    """Evaluate whether a photo candidate matches destination cityscape, landscape, nature, outdoors, or tourist attraction criteria.

    Returns (is_allowed, score).
    Returns (False, 0) if the photo depicts people, portraits, food, animals, or non-scenic objects.
    """
    tag_list = tags or []
    topic_list = topics or []

    # 1. Reject if topics explicitly belong to excluded categories
    if any(t.lower() in EXCLUDED_TOPICS for t in topic_list):
        return False, 0

    combined = f"{title_or_desc} {' '.join(tag_list)} {' '.join(topic_list)}"

    # 2. Reject if any excluded keyword is present (excluding "tourist attraction(s)")
    if EXCLUDED_PHOTO_REGEX.search(combined):
        return False, 0

    # 3. Calculate scenic score based on matching scenic requirements
    scenic_matches = SCENIC_PHOTO_REGEX.findall(combined)
    score = len(scenic_matches)

    # Bonus for scenic topics
    if any(t.lower() in SCENIC_TOPICS for t in topic_list):
        score += 2

    # Bonus for style-specific keywords if requested
    if style:
        style_lower = style.lower()
        if style_lower in ("nature", "outdoors", "adventure", "hiking", "national_park"):
            nature_matches = re.findall(
                r"\b(nature|natural|outdoors?|mountain|mountains|forest|lake|river|valley|canyon|park|landscape)\b",
                combined,
                re.IGNORECASE,
            )
            score += len(nature_matches) * 2
        elif style_lower in ("city", "nightlife", "architecture", "culture", "shopping", "sightseeing", "attractions"):
            city_matches = re.findall(
                r"\b(city|cityscape|skyline|architecture|buildings|landmark|tourist\s+attractions?|attractions?|tower|bridge|square)\b",
                combined,
                re.IGNORECASE,
            )
            score += len(city_matches) * 2
        elif style_lower in ("beach", "relaxation", "coastal", "resort"):
            beach_matches = re.findall(
                r"\b(beach|coast|coastline|ocean|sea|bay|island|shore|waterfront)\b",
                combined,
                re.IGNORECASE,
            )
            score += len(beach_matches) * 2

    return True, score


DEFAULT_DESTINATION_PHOTO_MAX_RANGE_KM = 50.0

KNOWN_CITY_COORDINATES: dict[str, tuple[float, float]] = {
    "paris": (48.8566, 2.3522),
    "barcelona": (41.3874, 2.1686),
    "girona": (41.9794, 2.8214),
    "montserrat": (41.5933, 1.8377),
    "sydney": (-33.8688, 151.2093),
    "tokyo": (35.6762, 139.6503),
    "washington": (38.9072, -77.0369),
    "philadelphia": (39.9526, -75.1652),
    "memphis": (35.1495, -90.0490),
    "jackson": (32.2988, -90.1848),
    "new york": (40.7128, -74.0060),
    "chicago": (41.8781, -87.6298),
    "nashville": (36.1627, -86.7816),
    "new orleans": (29.9511, -90.0715),
    "dallas": (32.7767, -96.7970),
    "houston": (29.7604, -95.3698),
    "austin": (30.2672, -97.7431),
    "west lafayette": (40.4259, -86.9081),
    "los angeles": (34.0522, -118.2437),
    "san francisco": (37.7749, -122.4194),
    "seattle": (47.6062, -122.3321),
    "miami": (25.7617, -80.1918),
    "las vegas": (36.1699, -115.1398),
    "london": (51.5072, -0.1276),
    "rome": (41.9028, 12.4964),
    "milan": (45.4642, 9.1900),
    "florence": (43.7696, 11.2558),
    "venice": (45.4408, 12.3155),
    "amsterdam": (52.3676, 4.9041),
    "berlin": (52.5200, 13.4050),
    "munich": (48.1351, 11.5820),
    "vienna": (48.2082, 16.3738),
    "prague": (50.0755, 14.4378),
    "dubai": (25.2048, 55.2708),
    "singapore": (1.3521, 103.8198),
    "bangkok": (13.7563, 100.5018),
    "toronto": (43.6532, -79.3832),
    "vancouver": (49.2827, -123.1207),
    "montreal": (45.5017, -73.5673),
}


def lookup_city_coordinates(text: Optional[str]) -> Optional[LatLng]:
    """Resolve coordinates for common destination cities when not explicitly provided."""
    if not text:
        return None
    lower = text.strip().lower()
    for city, (lat, lng) in KNOWN_CITY_COORDINATES.items():
        if lower == city or lower.startswith(f"{city},") or f" {city}" in lower or f"{city} " in lower:
            return LatLng(lat, lng)
    return None


def extract_photo_location(item: dict[str, Any]) -> Optional[LatLng]:
    """Extract geographic coordinates from photo candidate metadata if available."""
    # 1. Check Unsplash position dict under location
    loc = item.get("location")
    if isinstance(loc, dict):
        pos = loc.get("position")
        if isinstance(pos, dict):
            lat = pos.get("latitude")
            lng = pos.get("longitude")
            if lat is not None and lng is not None:
                try:
                    lat_f, lng_f = float(lat), float(lng)
                    if abs(lat_f) > 0.001 or abs(lng_f) > 0.001:
                        return LatLng(lat_f, lng_f)
                except (ValueError, TypeError):
                    pass
        lat = loc.get("latitude") or loc.get("lat")
        lng = loc.get("longitude") or loc.get("lng") or loc.get("lon")
        if lat is not None and lng is not None:
            try:
                lat_f, lng_f = float(lat), float(lng)
                if abs(lat_f) > 0.001 or abs(lng_f) > 0.001:
                    return LatLng(lat_f, lng_f)
            except (ValueError, TypeError):
                pass
        loc_name = loc.get("name") or loc.get("city")
        if loc_name:
            c = lookup_city_coordinates(str(loc_name))
            if c is not None:
                return c

    # 2. Check top-level coordinates or geometry
    coords = item.get("coordinates")
    if isinstance(coords, (list, tuple)) and len(coords) >= 2:
        try:
            return LatLng(float(coords[1]), float(coords[0]))
        except (ValueError, TypeError):
            pass
    geom = item.get("geometry")
    if isinstance(geom, dict):
        g_coords = geom.get("coordinates")
        if isinstance(g_coords, (list, tuple)) and len(g_coords) >= 2:
            try:
                return LatLng(float(g_coords[1]), float(g_coords[0]))
            except (ValueError, TypeError):
                pass

    return None


def is_photo_outside_range(
    item: dict[str, Any],
    location: LatLng,
    max_range_km: float = DEFAULT_DESTINATION_PHOTO_MAX_RANGE_KM,
) -> bool:
    """Check if a photo candidate has location data indicating it is outside max_range_km from location."""
    # 1. Direct coordinates
    photo_loc = extract_photo_location(item)
    if photo_loc is not None:
        dist_km = geo.haversine_km(location, photo_loc)
        if dist_km > max_range_km:
            return True

    # 2. Location name, alt text, or URL slug mentioning another known city outside range
    loc = item.get("location")
    loc_name = ""
    if isinstance(loc, dict):
        loc_name = str(loc.get("name") or loc.get("city") or "")
    alt = str(item.get("alt") or item.get("alt_description") or item.get("description") or "")
    url = str(item.get("url") or "")
    combined_text = f"{loc_name} {alt} {url}".lower()

    for city, (c_lat, c_lng) in KNOWN_CITY_COORDINATES.items():
        city_pt = LatLng(c_lat, c_lng)
        if geo.haversine_km(location, city_pt) > max_range_km:
            if re.search(rf"\b{re.escape(city)}\b", combined_text) or city.replace(" ", "-") in combined_text:
                return True

    return False


# A few hours: Mapillary's image links are signed and expire, and photos are rarely added to a place.
# Values are 1-tuples so "looked, no photo" (None inside) is remembered too.
_cache: TTLCache[tuple[Optional["PlacePhoto"]]] = TTLCache(6 * 3600, max_items=20_000)
_commons_found: TTLCache["PlacePhoto"] = TTLCache(7 * 24 * 3600, max_items=20_000)
_unsplash_found: TTLCache["PlacePhoto"] = TTLCache(7 * 24 * 3600, max_items=20_000)
_unsplash_query_cache: TTLCache[tuple[Optional["PlacePhoto"]]] = TTLCache(7 * 24 * 3600, max_items=5_000)
_pexels_found: TTLCache["PlacePhoto"] = TTLCache(7 * 24 * 3600, max_items=20_000)
_pexels_query_cache: TTLCache[tuple[Optional["PlacePhoto"]]] = TTLCache(7 * 24 * 3600, max_items=5_000)
_commons_limit: Optional[asyncio.Semaphore] = None


def _commons_slot() -> asyncio.Semaphore:
    global _commons_limit
    if _commons_limit is None:
        _commons_limit = asyncio.Semaphore(COMMONS_CONCURRENCY)
    return _commons_limit


@dataclass(frozen=True)
class PlacePhoto:
    url: str
    source: str  # "pexels" | "wikimedia" | "mapillary" | "default"
    credit: str  # what its CC / Pexels license requires shown with it
    credit_url: str


DEFAULT_FALLBACK_PHOTO: dict[str, str] = {
    "url": "https://images.unsplash.com/photo-1488646953014-85cb44e25828?auto=format&fit=crop&w=1200&q=80",
    "credit": "Unsplash",
    "credit_url": "https://unsplash.com",
}


def get_default_trip_photo(destination: str = "", style: Optional[str] = None) -> PlacePhoto:
    """Default scenic destination photo when no photo can be gotten for the main trip photo."""
    return PlacePhoto(
        url=DEFAULT_FALLBACK_PHOTO["url"],
        source="default",
        credit=DEFAULT_FALLBACK_PHOTO["credit"],
        credit_url=DEFAULT_FALLBACK_PHOTO["credit_url"],
    )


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
    def __init__(
        self,
        http: httpx.AsyncClient,
        user_agent: str,
        mapillary_token: Optional[str] = None,
        pexels_key: Optional[str] = None,
        unsplash_key: Optional[str] = None,
    ) -> None:
        self._http = http
        self._headers = {"User-Agent": user_agent}
        self._mapillary_token = mapillary_token
        self._pexels_key = pexels_key
        self._unsplash_key = unsplash_key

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

    async def find_destination_photo(
        self,
        destination: str,
        style: Optional[str] = None,
        location: Optional[LatLng] = None,
        max_range_km: float = DEFAULT_DESTINATION_PHOTO_MAX_RANGE_KM,
    ) -> PlacePhoto:
        """Find a scenic photo for a trip destination within a geographical range.

        Restricts retrieved photos to destination city, cityscape, landscape, nature, outdoors,
        and tourist attractions, rejecting photos of people, portraits, selfies, food, pets,
        and non-scenic objects, as well as photos located outside max_range_km of the destination location.
        Tries Unsplash first, then Pexels. If Unsplash/Pexels is rate-limited, unavailable,
        or yields no matching scenic results within range, strictly falls back to curated default scenic photos.
        """
        target_loc = location or lookup_city_coordinates(destination)
        cache_key = " ".join(_words(destination))
        if style:
            cache_key = f"{cache_key}:{style.lower()}"
        if target_loc:
            cache_key = f"{cache_key}:{round(target_loc.lat, 2)},{round(target_loc.lng, 2)}:{round(max_range_km)}"

        if cache_key:
            cached = _unsplash_query_cache.get(cache_key) or _pexels_query_cache.get(cache_key)
            if cached is not None and cached[0] is not None:
                return cached[0]

        if self._unsplash_key:
            try:
                photo = await self._unsplash(destination, style=style, location=target_loc, max_range_km=max_range_km)
                if photo:
                    if cache_key:
                        _unsplash_query_cache.put(cache_key, (photo,))
                    return photo
            except Exception as exc:
                logger.warning("Unsplash lookup failed for trip destination %r: %r", destination, exc)

        if self._pexels_key:
            try:
                photo = await self._pexels(destination, style=style, location=target_loc, max_range_km=max_range_km)
                if photo:
                    if cache_key:
                        _pexels_query_cache.put(cache_key, (photo,))
                    return photo
            except Exception as exc:
                logger.warning("Pexels lookup failed for trip destination %r: %r", destination, exc)

        default_photo = get_default_trip_photo(destination, style)
        if cache_key:
            _unsplash_query_cache.put(cache_key, (default_photo,))
        return default_photo

    async def find_by_query(
        self,
        query: str,
        location: Optional[LatLng] = None,
        style: Optional[str] = None,
    ) -> Optional[PlacePhoto]:
        """Find a scenic photo for a destination or named place. Checks Unsplash first, then Pexels, then Commons/Mapillary."""
        cache_key = " ".join(_words(query))
        if not cache_key:
            return None
        cached = _unsplash_query_cache.get(cache_key) or _pexels_query_cache.get(cache_key)
        if cached is not None:
            return cached[0]

        if self._unsplash_key:
            unsplash_photo = await self._unsplash(query, style=style, location=location)
            if unsplash_photo:
                _unsplash_query_cache.put(cache_key, (unsplash_photo,))
                return unsplash_photo

        if self._pexels_key:
            pexels_photo = await self._pexels(query, style=style, location=location)
            if pexels_photo:
                _pexels_query_cache.put(cache_key, (pexels_photo,))
                return pexels_photo

        if location is not None:
            photo = await self.find(query, location)
            if photo:
                _unsplash_query_cache.put(cache_key, (photo,))
                return photo

        _unsplash_query_cache.put(cache_key, (None,))
        return None

    async def _unsplash(
        self,
        query: str,
        style: Optional[str] = None,
        location: Optional[LatLng] = None,
        max_range_km: float = DEFAULT_DESTINATION_PHOTO_MAX_RANGE_KM,
    ) -> Optional[PlacePhoto]:
        if not self._unsplash_key:
            return None
        clean = query.split(",")[0].strip() or query
        if not name_words(clean):
            return None
        try:
            res = await self._http.get(
                UNSPLASH_SEARCH_API,
                headers={
                    "Authorization": f"Client-ID {self._unsplash_key}",
                    "Accept-Version": "v1",
                },
                params={"query": clean, "per_page": 15, "orientation": "landscape"},
                timeout=TIMEOUT_S,
            )
            if res.status_code in (429, 403):
                logger.warning("Unsplash API rate limited or quota exceeded (HTTP %d)", res.status_code)
                return None
            res.raise_for_status()
            data = res.json()
            results = list(data.get("results") or [])
            if not results:
                return None

            candidates: list[tuple[int, int, dict[str, Any]]] = []
            for idx, item in enumerate(results):
                alt = item.get("alt_description") or ""
                desc = item.get("description") or ""
                tags = [str(t.get("title") or "") for t in (item.get("tags") or [])]
                topics = list((item.get("topic_submissions") or {}).keys())

                is_allowed, score = evaluate_scenic_photo(
                    title_or_desc=f"{alt} {desc}",
                    tags=tags,
                    topics=topics,
                    style=style,
                )
                if not is_allowed:
                    continue

                if location is not None and is_photo_outside_range(item, location, max_range_km):
                    logger.info("Skipping Unsplash photo %r: outside %0.1f km range of %s", item.get("id"), max_range_km, location)
                    continue

                candidates.append((score, idx, item))

            if not candidates:
                logger.info("No Unsplash photos for %r passed the scenic restriction filter", query)
                return None

            candidates.sort(key=lambda c: (-c[0], c[1]))
            chosen = candidates[0][2]

            urls = chosen.get("urls") or {}
            img_url = urls.get("regular") or urls.get("full") or urls.get("small")
            if not img_url:
                return None
            user = chosen.get("user") or {}
            user_name = str(user.get("name") or user.get("username") or "").strip()
            credit = f"Photo by {user_name} on Unsplash" if user_name else "Unsplash"
            credit_url = str(
                (chosen.get("links") or {}).get("html")
                or (user.get("links") or {}).get("html")
                or "https://unsplash.com"
            )
            return PlacePhoto(img_url, "unsplash", credit, credit_url)
        except Exception as exc:
            logger.warning("Unsplash photo lookup failed for %r: %r", query, exc)
            return None

    async def _pexels(
        self,
        query: str,
        style: Optional[str] = None,
        location: Optional[LatLng] = None,
        max_range_km: float = DEFAULT_DESTINATION_PHOTO_MAX_RANGE_KM,
    ) -> Optional[PlacePhoto]:
        if not self._pexels_key:
            return None
        clean = query.split(",")[0].strip() or query
        if not name_words(clean):
            return None
        try:
            res = await self._http.get(
                PEXELS_SEARCH_API,
                headers={"Authorization": self._pexels_key},
                params={"query": clean, "per_page": 15, "orientation": "landscape"},
                timeout=TIMEOUT_S,
            )
            if res.status_code in (429, 403):
                logger.warning("Pexels API rate limited or quota exceeded (HTTP %d)", res.status_code)
                return None
            res.raise_for_status()
            data = res.json()
            photos_list = list(data.get("photos") or [])
            if not photos_list:
                return None

            candidates: list[tuple[int, int, dict[str, Any]]] = []
            for idx, item in enumerate(photos_list):
                alt = item.get("alt") or ""
                url_slug = str(item.get("url") or "").replace("-", " ")

                is_allowed, score = evaluate_scenic_photo(
                    title_or_desc=f"{alt} {url_slug}",
                    tags=[],
                    topics=[],
                    style=style,
                )
                if not is_allowed:
                    continue

                if location is not None and is_photo_outside_range(item, location, max_range_km):
                    logger.info("Skipping Pexels photo %r: outside %0.1f km range of %s", item.get("id"), max_range_km, location)
                    continue

                candidates.append((score, idx, item))

            if not candidates:
                logger.info("No Pexels photos for %r passed the scenic restriction filter", query)
                return None

            candidates.sort(key=lambda c: (-c[0], c[1]))
            chosen = candidates[0][2]

            src = chosen.get("src") or {}
            img_url = src.get("large2x") or src.get("large") or src.get("landscape") or src.get("original")
            if not img_url:
                return None
            photographer = str(chosen.get("photographer") or "").strip()
            credit = f"Photo by {photographer} on Pexels" if photographer else "Pexels"
            credit_url = str(chosen.get("url") or chosen.get("photographer_url") or "https://www.pexels.com")
            return PlacePhoto(img_url, "pexels", credit, credit_url)
        except Exception as exc:
            logger.warning("Pexels photo lookup failed for %r: %r", query, exc)
            return None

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
    _unsplash_found.clear()
    _unsplash_query_cache.clear()
    _pexels_found.clear()
    _pexels_query_cache.clear()

