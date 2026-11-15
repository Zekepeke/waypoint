"""Opening hours from TomTom Search for food, drink and shopping places, where OpenStreetMap has none.

OSM lists hours for only about a fifth of the places a plan holds (measured on real trips, 2026-10-23), and those
are mostly the restaurants, cafes and bars a schedule depends on. TomTom's nearby search returns hours for most of
them (36 of 40 near the Louvre) in one request. It has none for museums and sights, so those keep OSM's hours.

Used by the planner's place searches (opendata.search_nearby: hours are filled in before scheduling, so the plan,
its cards and edits all use them) and by the trip assistant for nearby places outside the plan.

TomTom gives hours as dates for the next seven days. A trip is usually further out than that, so they're read as a
typical week: each weekday's spans, and a weekday with none is closed. Hours taken into a plan are written in OSM's
format (format_opening_hours) and marked hours_source="tomtom" so the trip page can credit them. Results are cached
in memory for a day. The free plan allows 2,500 requests a day; TOMTOM_REQUESTS_PER_DAY keeps the process under it,
and past that, places keep OSM's hours.
"""

from __future__ import annotations

import asyncio
import logging
import re
import threading
import time
import unicodedata
from collections import deque
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Any, Optional

import httpx

from recommendation_system.domain.place import LatLng, Place
from recommendation_system.geo.distance import haversine_km
from recommendation_system.places.pacing import Breaker, Pacer
from recommendation_system.places.cache import TTLCache, point_key
from recommendation_system.places.http import shared_http
from recommendation_system.places.opening_hours import format_opening_hours

logger = logging.getLogger(__name__)

Periods = list[dict[str, Any]]

NEARBY_URL = "https://api.tomtom.com/search/2/nearbySearch/.json"
TIMEOUT_S = 4.0
MAX_RESULTS = 100  # TomTom's maximum for one request
MAX_RADIUS_M = 5000
# TomTom's free plan answers 429 past a few requests a second, and a plan's searches all start at once: requests
# are spaced to stay under it, and one rejected anyway is retried once.
MAX_PER_SECOND = 4
RETRY_AFTER_S = 1.0
# A TomTom result is the same place as one we have when their names match and they're this close.
MATCH_RADIUS_KM = 0.15
# A week with hours on fewer weekdays than this is more likely one odd week (holidays, a closure) than the place's
# usual schedule: it's treated as unknown rather than "closed the other days".
MIN_DAYS_FOR_A_WEEK = 4
SOURCE = "tomtom"

# Waypoint categories TomTom has hours for, and its category ids (restaurant, café/pub, nightlife, market,
# shopping center).
CATEGORY_SETS: dict[str, tuple[str, ...]] = {
    "restaurant": ("7315",),
    "cafe": ("9376",),
    "nightlife": ("9379", "9376"),  # pubs are under café/pub
    "market": ("7332",),
    "shopping": ("7373",),
}
HOURS_CATEGORIES = frozenset(CATEGORY_SETS)

_BAR_WORDS = ("bar", "pub", "night", "club", "cocktail", "wine", "beer")


@dataclass(frozen=True)
class LivePlace:
    id: str  # "tomtom:<id>"
    name: str
    category: str  # a Waypoint category
    location: LatLng
    address: Optional[str]
    periods: Optional[Periods]  # a typical week, day 0 = Sunday; None when TomTom had no hours


def _category(poi: dict[str, Any]) -> str:
    """TomTom's category ids (7315xxx restaurant, 9376xxx café/pub, 9379xxx nightlife, ...) as a Waypoint category.
    Café/pub places are told apart by their own labels ("café", "coffee shop" vs "pub", "bar"); the shared
    "café/pub" label says nothing either way."""
    ids = [str(c.get("id", "")) for c in poi.get("categorySet", [])]
    words = " ".join(str(c).lower() for c in poi.get("categories", []) if str(c).lower() != "café/pub")
    if any(i.startswith("9379") for i in ids):
        return "nightlife"
    if any(i.startswith("9376") for i in ids):
        return "nightlife" if any(w in words for w in _BAR_WORDS) else "cafe"
    if any(i.startswith("7332") for i in ids):
        return "market"
    if any(i.startswith("7373") for i in ids):
        return "shopping"
    return "restaurant"


def _sunday_weekday(d: date) -> int:
    return (d.weekday() + 1) % 7


def week_periods(opening_hours: Optional[dict[str, Any]]) -> Optional[Periods]:
    """TomTom's next-seven-days ranges as a typical week of opening periods (the shape Place.is_open_for reads)."""
    if not opening_hours:
        return None
    ranges = opening_hours.get("timeRanges")
    if not isinstance(ranges, list):
        return None
    periods: Periods = []
    seen: set[tuple[int, int, int]] = set()
    for time_range in ranges:
        try:
            start, end = time_range["startTime"], time_range["endTime"]
            start_day = _sunday_weekday(date.fromisoformat(start["date"]))
            end_day = _sunday_weekday(date.fromisoformat(end["date"]))
            key = (start_day, int(start["hour"]), int(start["minute"]))
        except (KeyError, TypeError, ValueError):
            continue
        if key in seen:  # an eighth day repeating the first weekday
            continue
        seen.add(key)
        periods.append({
            "open": {"day": start_day, "hour": int(start["hour"]), "minute": int(start["minute"])},
            "close": {"day": end_day, "hour": int(end["hour"]), "minute": int(end["minute"])},
        })
    if len({p["open"]["day"] for p in periods}) < MIN_DAYS_FOR_A_WEEK:
        return None  # no ranges, or too few to be a usual week: unknown, not "closed every day"
    return _join_at_midnight(periods)


def _join_at_midnight(periods: Periods) -> Periods:
    """TomTom splits a late night at midnight (Fri 11:00-24:00, Sat 00:00-02:00): join such pairs into one span
    (Fri 11:00 to Sat 02:00), the way OSM writes it. Two passes, so a tail listed before the span it continues
    (a week fetched on a Saturday starts with Friday night's 00:00-02:00) is still absorbed."""
    starts = {(p["open"]["day"], p["open"]["hour"], p["open"]["minute"]): i for i, p in enumerate(periods)}
    continues: dict[int, int] = {}  # period index -> index of the 00:00 period that continues it
    for i, period in enumerate(periods):
        close = period["close"]
        if (close["hour"], close["minute"]) == (0, 0):
            j = starts.get((close["day"], 0, 0))
            if j is not None and j != i:
                continues[i] = j
    absorbed = set(continues.values())
    joined: Periods = []
    for i, period in enumerate(periods):
        if i in absorbed:
            continue
        close, seen = period["close"], {i}
        j = continues.get(i)
        while j is not None and j not in seen:
            seen.add(j)
            close = periods[j]["close"]
            j = continues.get(j)
        joined.append({"open": period["open"], "close": close})
    return joined or periods  # every period continues another (open round the clock): keep them as they are


def _parse(result: dict[str, Any]) -> Optional[LivePlace]:
    poi = result.get("poi") or {}
    position = result.get("position") or {}
    name = poi.get("name")
    if not name or "lat" not in position or "lon" not in position:
        return None
    return LivePlace(
        id=f"tomtom:{result.get('id')}",
        name=str(name),
        category=_category(poi),
        location=LatLng(float(position["lat"]), float(position["lon"])),
        address=(result.get("address") or {}).get("freeformAddress"),
        periods=week_periods(poi.get("openingHours")),
    )


def _norm(name: str) -> str:
    """Letters and digits in any script, accents dropped: "Le Café Marly" -> "cafemarly", "京うどん 三よしや" kept."""
    text = "".join(c for c in unicodedata.normalize("NFKD", name.casefold()) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", "", re.sub(r"^(le|la|les|l|the|el|il)\s+", "", text))


def same_place(name: str, location: LatLng, other: LivePlace) -> bool:
    if haversine_km(location, other.location) > MATCH_RADIUS_KM:
        return False
    x, y = _norm(name), _norm(other.name)
    if not x or not y:
        return False
    return x == y or (min(len(x), len(y)) >= 5 and (x in y or y in x))


def fill_hours(places: Iterable[Place], live: Sequence[LivePlace]) -> int:
    """Give places with no hours the hours TomTom has for the same place. Returns how many it filled."""
    filled = 0
    with_hours = [p for p in live if p.periods is not None]
    for place in places:
        if place.opening_periods is not None or place.opening_hours:
            continue
        match = next((p for p in with_hours if same_place(place.name, place.location, p)), None)
        if match is None or match.periods is None:
            continue
        place.opening_periods = match.periods
        place.opening_hours = format_opening_hours(match.periods)
        place.hours_source = SOURCE
        filled += 1
    return filled


class _DailyCap:
    """At most `limit` TomTom requests in any 24 hours, for the whole process (planner and assistant together)."""

    def __init__(self) -> None:
        self._calls: deque[float] = deque()
        self._lock = threading.Lock()

    def take(self, limit: int) -> bool:
        now = time.monotonic()
        with self._lock:
            while self._calls and now - self._calls[0] >= 24 * 3600:
                self._calls.popleft()
            if len(self._calls) >= limit:
                return False
            self._calls.append(now)
            return True

    def reset(self) -> None:
        with self._lock:
            self._calls.clear()




# Every request asks for all of CATEGORY_SETS, so the meal, cafe and bar searches around one spot share it.
_cache: TTLCache[tuple[LivePlace, ...]] = TTLCache(ttl_s=24 * 3600, max_items=2000)
_running: dict[tuple[object, ...], "asyncio.Task[Optional[tuple[LivePlace, ...]]]"] = {}
_daily = _DailyCap()
_pacer = Pacer(MAX_PER_SECOND)  # requests spaced MAX_PER_SECOND apart across the process
_breaker = Breaker("TomTom")
ALL_CATEGORY_SET = ",".join(dict.fromkeys(i for ids in CATEGORY_SETS.values() for i in ids))


def _forget(key: tuple[object, ...]) -> "Callable[[asyncio.Task[Optional[tuple[LivePlace, ...]]]], None]":
    def done(task: "asyncio.Task[Optional[tuple[LivePlace, ...]]]") -> None:
        if _running.get(key) is task:
            del _running[key]
    return done


def reset_tomtom_state() -> None:
    _cache.clear()
    _running.clear()
    _daily.reset()
    _pacer.reset()
    _breaker.reset()


class TomTomHours:
    def __init__(self, api_key: Optional[str], *, requests_per_day: int = 2000,
                 http: Optional[httpx.AsyncClient] = None) -> None:
        self._key = api_key or ""
        self._per_day = requests_per_day
        self._http = http
        self.request_count = 0

    @property
    def configured(self) -> bool:
        return bool(self._key)

    async def nearby(self, center: LatLng, radius_km: float, categories: Iterable[str]) -> Optional[list[LivePlace]]:
        """Food, drink and shopping places near `center` with their hours, limited to `categories` (none: all of
        them). None when TomTom couldn't be asked (no key, the day's requests spent, or it failed), so the caller
        can fall back to OSM's hours."""
        wanted = set(categories) & HOURS_CATEGORIES
        radius_m = max(50, min(int(radius_km * 1000), MAX_RADIUS_M))
        key = (point_key(center.lat, center.lng), radius_m)
        places = _cache.get(key)
        if places is None:
            if not self.configured:
                return None
            task = _running.get(key)
            if task is None or task.get_loop() is not asyncio.get_running_loop():
                task = asyncio.get_running_loop().create_task(self._fetch(key, center, radius_m))
                _running[key] = task
                task.add_done_callback(_forget(key))
            # Shielded: a caller that stops waiting (the planner's grace period) leaves the request to finish and
            # fill the cache for the next search here.
            places = await asyncio.shield(task)
            if places is None:
                return None
        return [p for p in places if not wanted or p.category in wanted]

    def _client(self) -> httpx.AsyncClient:
        """The client to ask with. A search here outlives the planner that started it (nearby() shields it), so the
        planner's own client may be closed by the time it's sent (one that owned its connections, closed on exit):
        then the long-lived shared one carries it."""
        if self._http is not None and not self._http.is_closed:
            return self._http
        return shared_http()

    async def _fetch(self, key: tuple[object, ...], center: LatLng, radius_m: int) -> Optional[tuple[LivePlace, ...]]:
        for attempt in range(2):
            if _breaker.is_open():  # not connecting: OSM hours stand, without waiting out a timeout
                return None
            if not _daily.take(self._per_day):
                logger.warning("TomTom daily request cap (%d) reached; using OSM hours only", self._per_day)
                return None
            await _pacer.wait()
            self.request_count += 1
            try:
                response = await self._client().get(
                    NEARBY_URL,
                    params={
                        "key": self._key,
                        "lat": round(center.lat, 6),
                        "lon": round(center.lng, 6),
                        "radius": radius_m,
                        "limit": MAX_RESULTS,
                        "categorySet": ALL_CATEGORY_SET,
                        "openingHours": "nextSevenDays",
                        "language": "en-GB",
                    },
                    timeout=TIMEOUT_S,
                )
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                _breaker.failed()
                logger.warning("TomTom nearby search failed: %r", exc)
                return None
            except (httpx.HTTPError, RuntimeError) as exc:  # RuntimeError: its client closed while it waited
                logger.warning("TomTom nearby search failed: %r", exc)
                return None
            _breaker.succeeded()
            if response.status_code == 429 and attempt == 0:
                await asyncio.sleep(RETRY_AFTER_S)
                continue
            if response.status_code != 200:
                logger.warning("TomTom nearby search failed (%d): %s", response.status_code, response.text[:200])
                return None
            try:
                results = response.json().get("results") or []
            except ValueError as exc:
                logger.warning("TomTom answered with something other than JSON: %r", exc)
                return None
            places = tuple(p for p in (_parse(r) for r in results if isinstance(r, dict)) if p is not None)
            _cache.put(key, places)
            return places
        return None
