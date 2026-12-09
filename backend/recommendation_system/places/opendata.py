"""Real PlacesClient on open data, no Google: OpenStreetMap (via Geoapify) for areas and places,
Wikipedia for fame, landmarks and photos, Mapbox (or Geoapify) for driving routes."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import logging
import time
import unicodedata
from typing import Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system.config import RecommenderConfig, get_recommender_config, get_recommender_settings
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route
from recommendation_system.places.cache import TTLCache, point_key
from recommendation_system.places.geoapify import GeoapifyClient
from recommendation_system.places.mapbox import MapboxDirections
from recommendation_system.places.mapbox_geocoding import MapboxGeocoder, MapboxSuggestion, geoapify_type
from recommendation_system.places.photon import PhotonClient, photon_available, photon_unreliable
from recommendation_system.places.tomtom import HOURS_CATEGORIES, LivePlace, TomTomHours, fill_hours
from recommendation_system.places.destinations import DestinationStore, bundled_store
from recommendation_system.places.geoapify_usage import usage as geoapify_usage
from recommendation_system.places.stored_searches import (
    StoredSearches,
    place_from_dict,
    place_to_dict,
    stop_from_dict,
    stop_to_dict,
)
from recommendation_system.places.wikimedia import WikimediaClient

logger = logging.getLogger(__name__)

# Recent autocomplete answers, shared across requests: a query someone just typed is answered instantly.
AUTOCOMPLETE_CACHE_TTL_S = 24 * 3600
AUTOCOMPLETE_CACHE_MAX = 5000
_autocomplete_cache: dict[str, tuple[float, list[LocationOption]]] = {}
PARK_TAGS = ("nature_reserve", "national_park", "protected_area")
# Recent place and landmark searches, shared across requests (see places/cache.py): parsed places, copied out
# on every hit since generation fills in fields as sightings merge.
SEARCH_CACHE_TTL_S = 24 * 3600
# Place and landmark searches are kept a week: what's in a city changes slowly, and each one asked again costs credits.
PLACE_SEARCH_CACHE_TTL_S = 7 * 24 * 3600
_search_cache: TTLCache[list[Place]] = TTLCache(PLACE_SEARCH_CACHE_TTL_S, max_items=2000)
# A must-visit search Geoapify answered because Photon was down or slow: kept only briefly (and never stored), so the
# usual answer comes back once Photon does instead of the stand-in's being kept for a week.
FALLBACK_SEARCH_CACHE_TTL_S = 10 * 60
_fallback_search_cache: TTLCache[list[Place]] = TTLCache(FALLBACK_SEARCH_CACHE_TTL_S, max_items=500)
_area_cache: TTLCache[list[ResolvedStop]] = TTLCache(SEARCH_CACHE_TTL_S, max_items=500)  # stops, departure cities
# Driving routes, shared across requests: creating a road trip checks its legs, generating it routes it, and the
# plan page draws it, all over the same stops. An empty list remembers that there's no drivable route.
_route_cache: TTLCache[list[Route]] = TTLCache(SEARCH_CACHE_TTL_S, max_items=2000)


# Instant suggestions (autocomplete_fast): Mapbox answers while the full search (Geoapify, which ranks well but
# takes 0.5-8 s) is still going. A suggestion's id is a key into _suggestions, held in memory only for as long as
# the traveler may take to pick it (Mapbox's free geocoding may not be stored); picking one resolves it to the same
# place in OpenStreetMap (resolve_option), which is what a trip keeps.
SUGGESTION_PREFIX = "mbx_"
FAST_WAIT_S = 0.2  # the full search gets this long to answer first (Mapbox takes ~0.15 s)
PHOTON_HEDGE_S = 0.8  # a must-visit search waits this long for Photon before asking Geoapify too
# A food/drink/shop search waits at most this long for TomTom's hours once its own results are in (TomTom usually
# answers in ~0.2 s, alongside Geoapify); past it the places keep OSM's hours.
TOMTOM_GRACE_S = 1.0
_suggestions: TTLCache[MapboxSuggestion] = TTLCache(3600, max_items=20_000)
_resolved: TTLCache[LocationOption] = TTLCache(SEARCH_CACHE_TTL_S, max_items=5000)
# Full searches still running, by query: a second request for the same text (the picker asking for the full list
# after the instant one) waits for the same search instead of starting another.
_autocomplete_running: dict[str, "asyncio.Task[list[LocationOption]]"] = {}
# Writes to the stored searches, carried on after the search answers (held so they aren't collected mid-write).
_storing: set["asyncio.Task[None]"] = set()


def _plain(text: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)).strip()


def clear_route_caches() -> None:
    """Forget remembered routes, areas, suggestions and Photon outages (tests)."""
    from recommendation_system.places.photon import reset_availability
    _route_cache.clear()
    _area_cache.clear()
    _suggestions.clear()
    _resolved.clear()
    reset_availability()


def _copies(places: list[Place]) -> list[Place]:
    return [copy.copy(p) for p in places]


class OpenDataPlacesClient:
    """Use as `async with OpenDataPlacesClient() as client:`."""

    def __init__(
        self,
        geoapify_key: Optional[str] = None,
        mapbox_token: Optional[str] = None,
        config: Optional[RecommenderConfig] = None,
        http: Optional[httpx.AsyncClient] = None,
        owns_http: Optional[bool] = None,
        tomtom_key: Optional[str] = None,
        destinations: Optional[DestinationStore] = None,
        stored: Optional[StoredSearches] = None,
        daily_budget: int = 0,
    ) -> None:
        """Pass a long-lived `http` (owns_http=False) to reuse its connections across requests; by default
        a client passed in is still closed on exit, as before. `stored`: the searches kept in Firestore, under the
        memory cache. `daily_budget`: Geoapify credits a day (GEOAPIFY_DAILY_BUDGET) past which known spots are
        answered from stored searches and autocomplete asks Photon only; 0 never holds back."""
        settings = get_recommender_settings()
        self._config = config or get_recommender_config()
        self._destinations = destinations or bundled_store()
        self._stored = stored
        self._daily_budget = daily_budget
        self._owns_http = owns_http if owns_http is not None else True
        self._http = http or httpx.AsyncClient(timeout=self._config.search.timeout_s)
        limit = asyncio.Semaphore(self._config.search.concurrency)
        self.geoapify = GeoapifyClient(geoapify_key if geoapify_key is not None else settings.geoapify_api_key,
                                       self._http, self._config, limit)
        self.wikimedia = WikimediaClient(self._http, self._config, settings.wikimedia_user_agent)
        self.mapbox = MapboxDirections(mapbox_token if mapbox_token is not None else settings.mapbox_api_key,
                                       self._http, limit)
        self.mapbox_geocoder = MapboxGeocoder(
            mapbox_token if mapbox_token is not None else settings.mapbox_api_key, self._http)
        self.photon = PhotonClient(self._http, self._config, settings.wikimedia_user_agent)
        planning_key = settings.tomtom_api_key if settings.tomtom_hours_in_planning else None
        self.tomtom = TomTomHours(tomtom_key if tomtom_key is not None else planning_key,
                                  requests_per_day=settings.tomtom_requests_per_day, http=self._http)

    @property
    def request_count(self) -> int:
        return (self.geoapify.request_count + self.wikimedia.request_count + self.mapbox.request_count
                + self.photon.request_count + self.mapbox_geocoder.request_count + self.tomtom.request_count)

    async def __aenter__(self) -> "OpenDataPlacesClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def _over_budget(self) -> bool:
        return await geoapify_usage.over_budget(self._daily_budget)

    async def _recall(self, key: tuple[object, ...]) -> Optional[list[dict[str, object]]]:
        """The stored search for this key (Firestore), or None."""
        if self._stored is None:
            return None
        return await asyncio.to_thread(self._stored.get, key)

    def _keep(self, key: tuple[object, ...], kind: str, items: list[dict[str, object]], *,
              spot: Optional[str] = None, types: Optional[list[str]] = None) -> None:
        """Store a live search, in the background: the answer doesn't wait for the write."""
        if self._stored is None:
            return
        task = asyncio.create_task(asyncio.to_thread(self._stored.put, key, kind, items, spot=spot, types=types))
        _storing.add(task)
        task.add_done_callback(_storing.discard)

    async def autocomplete(self, text: str) -> list[LocationOption]:
        """Verified areas matching the text (_autocomplete_full), sharing a search for the same text that's
        already running."""
        key = " ".join(text.lower().split())
        hit = _autocomplete_cache.get(key)
        if hit and time.monotonic() - hit[0] < AUTOCOMPLETE_CACHE_TTL_S:
            return list(hit[1])
        return list(await self._full_search(key, text))

    def _full_search(self, key: str, text: str) -> "asyncio.Task[list[LocationOption]]":
        running = _autocomplete_running.get(key)
        if running is not None and not running.done() and running.get_loop() is asyncio.get_running_loop():
            return running
        task = asyncio.create_task(self._autocomplete_full(text))
        _autocomplete_running[key] = task

        def finished(done: "asyncio.Task[list[LocationOption]]") -> None:
            if _autocomplete_running.get(key) is done:
                del _autocomplete_running[key]
            if not done.cancelled():
                done.exception()  # a failure is the waiting request's to report; never "never retrieved"

        task.add_done_callback(finished)
        return task

    async def autocomplete_fast(self, text: str) -> tuple[list[LocationOption], bool]:
        """Suggestions in about 0.2 s, and whether they're the full search's. The full search (`autocomplete`)
        gets FAST_WAIT_S to answer; otherwise Mapbox's suggestions come back (ids from SUGGESTION_PREFIX, picked
        through resolve_option) while the full search carries on, and asking `autocomplete` for the same text then
        waits for it. Without Mapbox, or when it finds nothing, this is just `autocomplete`."""
        key = " ".join(text.lower().split())
        hit = _autocomplete_cache.get(key)
        if hit and time.monotonic() - hit[0] < AUTOCOMPLETE_CACHE_TTL_S:
            return list(hit[1]), True
        full = self._full_search(key, text)
        if not self.mapbox_geocoder.configured:
            return list(await full), True
        quick = asyncio.create_task(self.mapbox_geocoder.suggest(text))
        await asyncio.wait({full}, timeout=FAST_WAIT_S)
        if full.done() and not full.cancelled() and full.exception() is None:
            quick.cancel()
            return list(full.result()), True
        try:
            suggestions = await quick
        except PlacesUnavailable:
            suggestions = []
        if full.done() and not full.cancelled() and full.exception() is None:
            return list(full.result()), True
        if not suggestions:
            return list(await full), True
        return [self._offer(s) for s in suggestions], False

    @staticmethod
    def _offer(suggestion: MapboxSuggestion) -> LocationOption:
        digest = hashlib.sha1(f"{suggestion.description}|{suggestion.lat:.5f}|{suggestion.lng:.5f}".encode())
        place_id = SUGGESTION_PREFIX + digest.hexdigest()[:20]
        _suggestions.put(place_id, suggestion)
        return LocationOption(place_id=place_id, name=suggestion.name, description=suggestion.description,
                              types=list(suggestion.types))

    async def resolve_option(self, place_id: str) -> Optional[LocationOption]:
        """The OpenStreetMap place (a Geoapify id, as autocomplete gives) an instant suggestion stands for: the
        area of that kind at its point, if it has the same name, else the first area of that name (one Geoapify
        call, rarely two; cached).
        None for other ids, an expired suggestion, or no such area."""
        if not place_id.startswith(SUGGESTION_PREFIX):
            return None
        if (hit := _resolved.get(place_id)) is not None:
            return hit
        suggestion = _suggestions.get(place_id)
        if suggestion is None:
            return None
        wanted = _plain(suggestion.name)

        def same_name(option: LocationOption) -> bool:
            name = _plain(option.name)
            return name == wanted or name.startswith(wanted) or wanted.startswith(name)

        found: Optional[LocationOption] = None
        try:
            # Cities, regions and countries: the area of that kind at the suggestion's point (one quick call).
            if suggestion.feature_type in ("place", "region", "country", "district"):
                at_point = await self.geoapify.reverse_area(suggestion.lat, suggestion.lng,
                                                            geoapify_type(suggestion))
                found = next((o for o in at_point if same_name(o)), None)
            # Anything else (parks, neighborhoods) or no match: what the full search offers for that name, which
            # finds parks too; it's usually cached already, from the picker asking for the full list.
            if found is None:
                offered = await self.autocomplete(suggestion.name)
                found = next((o for o in offered if _plain(o.name) == wanted), None) or next(
                    (o for o in offered if same_name(o)), None)
            if found is None:
                named = await self.geoapify.search_areas(suggestion.description, geoapify_type(suggestion))
                found = next((o for o in named if same_name(o)), None)
        except PlacesUnavailable:
            logger.warning("Couldn't resolve suggestion %r", suggestion.description)
            return None
        if found is not None:
            _resolved.put(place_id, found)
        return found

    async def _autocomplete_full(self, text: str) -> list[LocationOption]:
        """Verified areas matching the text, in about a second at worst.

        Geoapify ranks by importance ("Barc" -> Barcelona) but takes 0.3-7 s; Photon answers in 0.1-0.6 s
        and finds parks by name, but ranks short prefixes poorly ("Barc" -> a French village first). Both
        are asked at once: Geoapify's list (plus Photon's parks) if it answers within
        search.geoapify_autocomplete_wait_s, otherwise Photon's. Answers are cached for a day."""
        key = " ".join(text.lower().split())
        hit = _autocomplete_cache.get(key)
        if hit and time.monotonic() - hit[0] < AUTOCOMPLETE_CACHE_TTL_S:
            return list(hit[1])
        if await self._over_budget():  # past the day's Geoapify budget: Photon (free) answers alone
            return list(await self.photon.autocomplete(text))

        geoapify = asyncio.create_task(self.geoapify.autocomplete_once(text))
        photon = asyncio.create_task(self.photon.autocomplete(text))

        ranked: Optional[list[LocationOption]] = None
        found: Optional[list[LocationOption]] = None

        await asyncio.wait([geoapify], timeout=self._config.search.geoapify_autocomplete_wait_s)
        if geoapify.done() and not geoapify.exception():
            ranked = geoapify.result()
            if not photon.done():
                try:
                    await asyncio.wait([photon], timeout=0.1)
                except Exception:
                    pass
            if photon.done() and not photon.exception():
                found = photon.result()
            elif not photon.done():
                photon.cancel()
        else:
            if not geoapify.done() and not photon.done():
                await asyncio.wait([geoapify, photon], return_when=asyncio.FIRST_COMPLETED)

            if photon.done() and not photon.exception():
                found = photon.result()
            elif not photon.done() and geoapify.done() and not geoapify.exception():
                ranked = geoapify.result()
            elif not photon.done():
                try:
                    found = await photon
                except (PlacesUnavailable, Exception):
                    found = None

            if found:
                if not geoapify.done():
                    geoapify.cancel()
            else:
                if not geoapify.done():
                    try:
                        ranked = await geoapify
                    except (PlacesUnavailable, Exception):
                        ranked = None
                elif not geoapify.cancelled() and not geoapify.exception():
                    ranked = geoapify.result()
                if not photon.done():
                    photon.cancel()

        if ranked:
            names = {(o.name.lower(), o.description.split(", ")[-1].lower()) for o in ranked}
            parks = [o for o in found or [] if any(t in " ".join(o.types) for t in PARK_TAGS)
                     and (o.name.lower(), o.description.split(", ")[-1].lower()) not in names]
            # "Yosemite" means the park, not the small places that share its first word: a park whose name
            # starts with the query leads, unless Geoapify's best match is named exactly what was typed.
            exact = ranked[0].name.lower() == key
            if parks and not exact and any(o.name.lower().startswith(key) for o in parks):
                options = (parks + ranked)[:8]
            else:
                options = (ranked + parks)[:8]
        elif found is not None:
            options = found
        elif ranked is not None:
            options = ranked
        else:
            logger.warning("Autocomplete: Photon and Geoapify both unavailable")
            raise PlacesUnavailable()

        if len(_autocomplete_cache) >= AUTOCOMPLETE_CACHE_MAX:
            for old in list(_autocomplete_cache)[: AUTOCOMPLETE_CACHE_MAX // 10]:
                del _autocomplete_cache[old]
        _autocomplete_cache[key] = (time.monotonic(), options)
        return list(options)

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        """Cached for a day like other lookups, so re-planning (or pricing a departure city) costs no credits."""
        key = ("area", self._config.version, place_id)
        if (hit := _area_cache.get(key)) is None and (stored := await self._recall(key)) is not None:
            hit = [stop_from_dict(d) for d in stored]
            _area_cache.put(key, hit)
        if hit is not None:
            found = hit[0] if hit else None
        else:
            found = await self.geoapify.place_area(place_id, 0, "")
            _area_cache.put(key, [found] if found else [])
            self._keep(key, "area", [stop_to_dict(found)] if found else [])
        if found is None:
            return None
        # A copy per caller: search widens a stop's area and counts its bubbles on the object.
        stop = copy.deepcopy(found)
        stop.index, stop.query, stop.name = index, query, query or stop.name
        return stop

    async def place_details(self, place_id: str) -> Optional[Place]:
        key = ("details", self._config.version, place_id)
        if (hit := _search_cache.get(key)) is None and (stored := await self._recall(key)) is not None:
            hit = [place_from_dict(d) for d in stored]
            _search_cache.put(key, hit)
        if hit is not None:
            return copy.copy(hit[0]) if hit else None
        place = await self.geoapify.place_details(place_id)
        _search_cache.put(key, [copy.copy(place)] if place else [])
        self._keep(key, "details", [place_to_dict(place)] if place else [])
        return place

    async def search_places(
        self, query: str, bounds: Optional[tuple[LatLng, LatLng]], near: Optional[LatLng] = None,
    ) -> list[Place]:
        """Photon (free, ~0.1-0.6 s); Geoapify geocoding (1 credit, 0.5-2 s) if Photon is down, or hasn't
        answered within PHOTON_HEDGE_S (then whichever answers first). Searches are cached for a day."""
        key = ("places", self._config.version, " ".join(query.lower().split()),
               tuple(round(c, 3) for p in bounds or () for c in (p.lat, p.lng)),
               point_key(near.lat, near.lng) if near else None)
        if (hit := _search_cache.get(key)) is not None:
            return _copies(hit)
        if (stored := await self._recall(key)) is not None:
            places = [place_from_dict(d) for d in stored]
            _search_cache.put(key, _copies(places))
            return places
        if (hit := _fallback_search_cache.get(key)) is not None:
            return _copies(hit)
        places, fell_back = await self._search_places(query, bounds, near)
        if fell_back:
            _fallback_search_cache.put(key, _copies(places))
            return places
        _search_cache.put(key, _copies(places))
        self._keep(key, "places", [place_to_dict(p) for p in places])
        return places

    async def _search_places(
        self, query: str, bounds: Optional[tuple[LatLng, LatLng]], near: Optional[LatLng],
    ) -> tuple[list[Place], bool]:
        """The places found, and whether Geoapify answered in Photon's place (a stand-in, not kept for long)."""
        if not photon_available():
            return await self.geoapify.search_places(query, bounds, near), True
        photon = asyncio.create_task(self.photon.search_places(query, bounds, near))
        # Photon failed recently: try it, but ask Geoapify at the same time instead of waiting for it first.
        await asyncio.wait({photon}, timeout=0 if photon_unreliable() else PHOTON_HEDGE_S)
        if photon.done() and photon.exception() is None:
            return photon.result(), False
        if photon.done():
            logger.warning("Photon unavailable for a must-visit search; falling back to Geoapify")
            return await self.geoapify.search_places(query, bounds, near), True
        # Photon is slow today: ask Geoapify too and take the first answer.
        geoapify = asyncio.create_task(self.geoapify.search_places(query, bounds, near))
        pending: set[asyncio.Task[list[Place]]] = {photon, geoapify}
        failure: Optional[BaseException] = None
        while pending:
            done, pending = await asyncio.wait(pending, return_when=asyncio.FIRST_COMPLETED)
            for task in done:
                if task.exception() is None:
                    for other in pending:
                        other.cancel()
                    return task.result(), task is geoapify
                failure = task.exception()
        assert failure is not None
        raise failure

    async def search_landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        key = ("landmarks", self._config.version, point_key(center.lat, center.lng), round(radius_km, 2))
        if (hit := _search_cache.get(key)) is not None:
            return _copies(hit)
        places = await self.wikimedia.landmarks(center, radius_km)
        _search_cache.put(key, _copies(places))
        return places

    async def stored_destinations_cover(self, *points: LatLng) -> bool:
        stored = await self._destinations.get()
        return stored is not None and all(stored.covers(p) for p in points)

    async def search_destinations(self, center: LatLng, radius_km: float) -> list[Place]:
        """Places worth a trip of their own near the center. From the stored list (places/destinations.py) where it
        covers the center: no request at all. Elsewhere one live Wikidata query over the whole area (see
        WikimediaClient.destinations), cached for a day, the center and radius rounded so a trip generated again
        reuses it."""
        stored = await self._destinations.get()
        if stored is not None and stored.covers(center):
            return stored.near(center, radius_km)
        key = ("destinations", self._config.version, point_key(center.lat, center.lng), round(radius_km / 10) * 10)
        if (hit := _search_cache.get(key)) is not None:
            return _copies(hit)
        places = await self.wikimedia.destinations(center, radius_km)
        _search_cache.put(key, _copies(places))
        return places

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        """OSM places of these types. Meal searches and activity searches get their own result caps
        (search.max_meal_results / max_activity_results).

        Both at once (a bubble's things to do and places to eat) are one request, capped at the two caps together:
        half the requests for the same results wherever the circle holds fewer places than that. Where it holds more
        (a dense city), the nearest of one kind can crowd out the other, so a kind that got under half its own cap
        is asked for again on its own."""
        s = self._config.search
        meal_types = set(self._config.meal_types())
        meals = [t for t in included_types if t in meal_types]
        acts = [t for t in included_types if t not in meal_types]
        if not meals or not acts:
            limit = s.max_meal_results if not acts else s.max_activity_results
            return await self._search_once(center, radius_km, included_types, limit)

        limit = s.max_meal_results + s.max_activity_results
        found = await self._search_once(center, radius_km, included_types, limit)
        if len(found) < limit:
            return found

        def is_meal(place: Place) -> bool:
            return place.primary_type in meal_types or bool(meal_types & set(place.types))

        ate = sum(is_meal(p) for p in found)
        short = [(kind, cap) for kind, got, cap in ((meals, ate, s.max_meal_results),
                                                     (acts, len(found) - ate, s.max_activity_results))
                 if got < cap / 2]
        if not short:
            return found
        seen = {p.id for p in found}
        for kind, cap in short:
            try:
                more = await self._search_once(center, radius_km, kind, cap)
            except PlacesUnavailable:
                continue  # the combined answer still stands
            found += [p for p in more if p.id not in seen]
            seen |= {p.id for p in more}
        return found

    async def _search_once(self, center: LatLng, radius_km: float, included_types: list[str],
                           limit: int) -> list[Place]:
        """One Geoapify search for these types, at most `limit` places, with opening hours and fame filled in."""
        s = self._config.search
        categories = self._config.sources.geoapify_categories(included_types)
        # The categories sorted: the same styles picked in another order are the same search.
        spot = (point_key(center.lat, center.lng), round(radius_km, 2), limit)
        key = ("nearby", self._config.version, spot[0], spot[1], tuple(sorted(categories)), limit)
        if (hit := _search_cache.get(key)) is not None:
            return _copies(hit)
        spot_id = repr(("nearby", self._config.version) + spot)
        if (stored := await self._recall(key)) is not None:
            places = [place_from_dict(d) for d in stored]
            _search_cache.put(key, _copies(places))
            return places
        if self._stored is not None and await self._over_budget():
            # Past the day's credits: a spot already searched for other kinds of places answers with its places
            # of these kinds (fewer, maybe, but no credits). Kept in memory only: a live search may replace it.
            known = await asyncio.to_thread(self._stored.any_at, spot_id, included_types)
            if known is not None:
                places = [place_from_dict(d) for d in known]
                _search_cache.put(key, _copies(places))
                return places
        radius = min(radius_km, s.max_radius_km)
        hours = self._hours_categories(included_types)
        hours_task = (asyncio.create_task(self.tomtom.nearby(center, radius, hours))
                      if hours and self.tomtom.configured else None)
        try:
            places = await self.geoapify.search(center, radius, categories, limit)
        except BaseException:
            if hours_task is not None:
                hours_task.cancel()
            raise
        if hours_task is not None:
            live = await self._tomtom_result(hours_task)
            if live:
                fill_hours(places, live)
        if self._config.sources.osm_fame_lookups:
            # Fame for OSM places that link to Wikidata (the Colosseum, a famous restaurant), pooled with the
            # landmark searches' lookups: a few batched calls per trip, and sights a landmark search missed
            # still rank by fame.
            fame = await self.wikimedia.sitelink_counts([p.wikidata for p in places if p.wikidata])
            for place in places:
                place.notability = max(place.notability, fame.get(place.wikidata or "", 0))
        _search_cache.put(key, _copies(places))
        self._keep(key, "nearby", [place_to_dict(p) for p in places], spot=spot_id, types=included_types)
        return places

    def _hours_categories(self, included_types: list[str]) -> frozenset[str]:
        """The searched types' categories that TomTom has hours for (restaurant, cafe, nightlife, market, shopping)."""
        wanted = set(included_types)
        return frozenset(
            name for name, category in self._config.categories.items()
            if name in HOURS_CATEGORIES and wanted & set(category.types)
        )

    @staticmethod
    async def _tomtom_result(task: "asyncio.Task[Optional[list[LivePlace]]]") -> Optional[list[LivePlace]]:
        try:
            return await asyncio.wait_for(task, TOMTOM_GRACE_S)
        except asyncio.TimeoutError:
            logger.info("TomTom hours took longer than %.1fs; keeping OSM hours for this search", TOMTOM_GRACE_S)
            return None
        except Exception as exc:  # hours are a bonus: never fail a search over them
            logger.warning("TomTom hours lookup failed: %r", exc)
            return None

    async def compute_route(self, stops: list[LatLng]) -> Route:
        key = ("route", tuple(point_key(p.lat, p.lng) for p in stops))
        if (hit := _route_cache.get(key)) is not None:
            if not hit:
                raise RouteNotDrivable()
            return copy.deepcopy(hit[0])
        try:
            route = await self._compute_route(stops)
        except RouteNotDrivable:
            _route_cache.put(key, [])
            raise
        _route_cache.put(key, [copy.deepcopy(route)])
        return route

    async def _compute_route(self, stops: list[LatLng]) -> Route:
        if self.mapbox.configured:
            try:
                routes = await self.mapbox.routes(stops)
                if routes:
                    return routes[0]
                raise RouteNotDrivable()
            except PlacesUnavailable:
                logger.warning("Mapbox Directions unavailable; falling back to Geoapify routing")
        return await self.geoapify.route(stops)

    async def compute_leg_routes(
        self, origin: LatLng, destination: LatLng, *, alternatives: bool = False, avoid_highways: bool = False
    ) -> list[Route]:
        """Mapbox's best route and alternatives; Geoapify (one route, no alternatives) if Mapbox is down."""
        key = ("legs", point_key(origin.lat, origin.lng), point_key(destination.lat, destination.lng),
               alternatives, avoid_highways)
        if (hit := _route_cache.get(key)) is not None:
            return copy.deepcopy(hit)
        routes = await self._compute_leg_routes(origin, destination, alternatives=alternatives,
                                                avoid_highways=avoid_highways)
        if routes:
            _route_cache.put(key, copy.deepcopy(routes))
        return routes

    async def _compute_leg_routes(
        self, origin: LatLng, destination: LatLng, *, alternatives: bool, avoid_highways: bool
    ) -> list[Route]:
        if self.mapbox.configured:
            try:
                return await self.mapbox.routes([origin, destination], alternatives=alternatives,
                                                avoid_highways=avoid_highways)
            except PlacesUnavailable:
                logger.warning("Mapbox Directions unavailable; falling back to Geoapify routing")
        return [await self.geoapify.route([origin, destination], avoid_highways=avoid_highways)]
