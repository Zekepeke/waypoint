"""Real PlacesClient on open data, no Google: OpenStreetMap (via Geoapify) for areas and places,
Wikipedia for fame, landmarks and photos, Mapbox (or Geoapify) for driving routes."""

from __future__ import annotations

import asyncio
import logging
import time
from typing import Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system.config import RecommenderConfig, get_recommender_config, get_recommender_settings
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route
from recommendation_system.places.geoapify import GeoapifyClient
from recommendation_system.places.mapbox import MapboxDirections
from recommendation_system.places.photon import PhotonClient
from recommendation_system.places.wikimedia import WikimediaClient

logger = logging.getLogger(__name__)

# Recent autocomplete answers, shared across requests: a query someone just typed is answered instantly.
AUTOCOMPLETE_CACHE_TTL_S = 24 * 3600
AUTOCOMPLETE_CACHE_MAX = 5000
_autocomplete_cache: dict[str, tuple[float, list[LocationOption]]] = {}
PARK_TAGS = ("nature_reserve", "national_park", "protected_area")


class OpenDataPlacesClient:
    """Use as `async with OpenDataPlacesClient() as client:`."""

    def __init__(
        self,
        geoapify_key: Optional[str] = None,
        mapbox_token: Optional[str] = None,
        config: Optional[RecommenderConfig] = None,
        http: Optional[httpx.AsyncClient] = None,
        owns_http: Optional[bool] = None,
    ) -> None:
        """Pass a long-lived `http` (owns_http=False) to reuse its connections across requests; by default
        a client passed in is still closed on exit, as before."""
        settings = get_recommender_settings()
        self._config = config or get_recommender_config()
        self._owns_http = owns_http if owns_http is not None else True
        self._http = http or httpx.AsyncClient(timeout=self._config.search.timeout_s)
        limit = asyncio.Semaphore(self._config.search.concurrency)
        self.geoapify = GeoapifyClient(geoapify_key if geoapify_key is not None else settings.geoapify_api_key,
                                       self._http, self._config, limit)
        self.wikimedia = WikimediaClient(self._http, self._config, settings.wikimedia_user_agent)
        self.mapbox = MapboxDirections(mapbox_token if mapbox_token is not None else settings.mapbox_api_key,
                                       self._http, limit)
        self.photon = PhotonClient(self._http, self._config, settings.wikimedia_user_agent)

    @property
    def request_count(self) -> int:
        return (self.geoapify.request_count + self.wikimedia.request_count + self.mapbox.request_count
                + self.photon.request_count)

    async def __aenter__(self) -> "OpenDataPlacesClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        if self._owns_http:
            await self._http.aclose()

    async def autocomplete(self, text: str) -> list[LocationOption]:
        """Verified areas matching the text, in about a second at worst.

        Geoapify ranks by importance ("Barc" -> Barcelona) but takes 0.3-7 s; Photon answers in 0.1-0.6 s
        and finds parks by name, but ranks short prefixes poorly ("Barc" -> a French village first). Both
        are asked at once: Geoapify's list (plus Photon's parks) if it answers within
        search.geoapify_autocomplete_wait_s, otherwise Photon's. Answers are cached for a day."""
        key = " ".join(text.lower().split())
        hit = _autocomplete_cache.get(key)
        if hit and time.monotonic() - hit[0] < AUTOCOMPLETE_CACHE_TTL_S:
            return list(hit[1])

        geoapify = asyncio.create_task(self.geoapify.autocomplete_once(text))
        photon = asyncio.create_task(self.photon.autocomplete(text))
        await asyncio.wait([geoapify], timeout=self._config.search.geoapify_autocomplete_wait_s)
        ranked = geoapify.result() if geoapify.done() and not geoapify.exception() else None
        if not geoapify.done():
            geoapify.cancel()
        try:
            found = await photon
        except PlacesUnavailable:
            found = None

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
        else:
            logger.warning("Autocomplete: Photon and Geoapify both unavailable")
            raise PlacesUnavailable()

        if len(_autocomplete_cache) >= AUTOCOMPLETE_CACHE_MAX:
            for old in list(_autocomplete_cache)[: AUTOCOMPLETE_CACHE_MAX // 10]:
                del _autocomplete_cache[old]
        _autocomplete_cache[key] = (time.monotonic(), options)
        return list(options)

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        return await self.geoapify.place_area(place_id, index, query)

    async def search_landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        return await self.wikimedia.landmarks(center, radius_km)

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        """OSM places of these types. Meal searches and activity searches get their own result caps
        (search.max_meal_results / max_activity_results)."""
        s = self._config.search
        meal_types = set(self._config.meal_types())
        limit = s.max_meal_results if set(included_types) <= meal_types else s.max_activity_results
        categories = self._config.sources.geoapify_categories(included_types)
        return await self.geoapify.search(center, min(radius_km, s.max_radius_km), categories, limit)

    async def compute_route(self, stops: list[LatLng]) -> Route:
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
        if self.mapbox.configured:
            try:
                return await self.mapbox.routes([origin, destination], alternatives=alternatives,
                                                avoid_highways=avoid_highways)
            except PlacesUnavailable:
                logger.warning("Mapbox Directions unavailable; falling back to Geoapify routing")
        return [await self.geoapify.route([origin, destination], avoid_highways=avoid_highways)]
