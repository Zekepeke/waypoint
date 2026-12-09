"""Geoapify: hosted OpenStreetMap geocoding, places and routing. Data is ODbL, so results may be stored.

Free plan: 3,000 credits/day, 5 requests/s; Places costs 1 credit per 20 results, everything else 1 per call.
"""

from __future__ import annotations

import asyncio
import logging
import re
import unicodedata
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route, RouteLeg
from recommendation_system.geo import haversine_km
from recommendation_system.places.parsing import (
    circle_filter,
    matches_any,
    parse_bbox,
    parse_place,
    place_id as make_place_id,
    rect_filter,
    text,
)
from recommendation_system.places.geoapify_usage import credits_for, usage
from recommendation_system.places.pacing import Breaker, Pacer
from recommendation_system.places.photon import parse_osm_place_id

logger = logging.getLogger(__name__)

BASE_URL = "https://api.geoapify.com"
# Autocomplete is user-facing but outside the generation budget, and Geoapify's answers to it vary
# (1-7 s for a new query), so it gets more time than the place searches (search.timeout_s).
AUTOCOMPLETE_TIMEOUT_S = 8.0
SAME_PLACE_M = 300  # must-visit search: same name this close is the same place


def _match_share(name: str, wanted: list[str]) -> float:
    """How much of what was typed (its words, plain) a name matches: a typed word matches a word of the name that
    starts with it, or that it starts with."""
    if not wanted:
        return 0.0
    words = _plain(name).split()
    return sum(1 for w in wanted if any(word.startswith(w) or w.startswith(word) for word in words)) / len(wanted)


def _plain(text: str) -> str:
    """Lowercase without accents: "Sagrada Família" and "Sagrada Familia" are the same name."""
    return "".join(c for c in unicodedata.normalize("NFKD", text.lower()) if not unicodedata.combining(c)).strip()
UNSUPPORTED_CATEGORY = re.compile(r'Category \\?"([\w.\-]+)\\?" is not supported')


# Shared by every Geoapify client in the process: its plan's limit is per key, not per request (search.geoapify_*).
_pacer: Optional[Pacer] = None
_breaker = Breaker("Geoapify")


def _pace(config: RecommenderConfig) -> Pacer:
    global _pacer
    rate = config.search.geoapify_requests_per_second
    if _pacer is None or _pacer.per_second != rate:
        _pacer = Pacer(rate)
    return _pacer


def reset_geoapify_state() -> None:
    """Tests: no pacing carried over, the breaker closed, and no credits counted."""
    if _pacer is not None:
        _pacer.reset()
    _breaker.reset()
    usage.reset()


class UnsupportedCategory(PlacesUnavailable):
    def __init__(self, category: str) -> None:
        super().__init__()
        self.category = category


class GeoapifyClient:
    def __init__(self, api_key: Optional[str], http: httpx.AsyncClient, config: RecommenderConfig,
                 limit: asyncio.Semaphore) -> None:
        self._key = api_key
        self._http = http
        self._config = config
        self._limit = limit
        self.request_count = 0

    async def _get(self, path: str, params: dict[str, Any], missing_ok: bool = False,
                   timeout_s: Optional[float] = None) -> Optional[dict[str, Any]]:
        """GET a Geoapify endpoint. With missing_ok, a 400/404 (an id it doesn't know) returns None."""
        if not self._key:
            logger.error("GEOAPIF_API_KEY is not set")
            raise PlacesUnavailable()
        if _breaker.is_open():  # it isn't connecting: don't wait out another timeout for nothing
            raise PlacesUnavailable()
        await _pace(self._config).wait()  # under the free plan's requests a second
        async with self._limit:
            self.request_count += 1
            try:
                res = await self._http.get(f"{BASE_URL}{path}", params={**params, "apiKey": self._key},
                                           **({"timeout": timeout_s} if timeout_s else {}))
            except (httpx.ConnectError, httpx.ConnectTimeout) as exc:
                _breaker.failed()
                logger.warning("Geoapify request failed: %r", exc)
                raise PlacesUnavailable() from exc
            except httpx.HTTPError as exc:
                logger.warning("Geoapify request failed: %r", exc)
                raise PlacesUnavailable() from exc
        _breaker.succeeded()
        if missing_ok and res.status_code in (400, 404):
            return None
        if res.status_code == 400 and (bad := UNSUPPORTED_CATEGORY.search(res.text)):
            raise UnsupportedCategory(bad.group(1))
        if res.status_code != 200:
            logger.warning("Geoapify %s returned %s: %s", path, res.status_code, res.text[:300])
            raise PlacesUnavailable()
        data = res.json()
        usage.record(credits_for(path, data))  # the day's credits (GEOAPIFY_DAILY_BUDGET)
        return data

    async def _get_json(self, path: str, params: dict[str, Any], timeout_s: Optional[float] = None) -> dict[str, Any]:
        data = await self._get(path, params, timeout_s=timeout_s)
        assert data is not None
        return data

    # --- Areas (stops) ---

    def _is_area(self, props: dict[str, Any]) -> bool:
        s = self._config.search
        if props.get("result_type") in s.area_types:
            return True
        categories = [c for c in str(props.get("category") or "").split(";") if c]
        categories += list(props.get("categories") or [])
        return any(c == a or c.startswith(a + ".") for c in categories for a in s.area_categories)

    async def autocomplete(self, text: str) -> list[LocationOption]:
        """Cities, regions, countries and parks matching the text; businesses sharing the name are dropped.
        Parks only come back once "National Park" is typed, so that query is asked too, at the same time
        (one round trip, not two); if only it fails, the main results still stand."""
        suffix = self._config.search.park_suffix
        if not suffix or suffix.strip().lower() in text.lower():
            return await self._autocomplete(text)
        main, parks = await asyncio.gather(self._autocomplete(text), self._autocomplete(text + suffix),
                                           return_exceptions=True)
        if isinstance(main, BaseException):
            raise main
        if isinstance(parks, BaseException) or any("park" in " ".join(o.types) for o in main):
            return main
        seen = {o.place_id for o in main}
        return main + [o for o in parks
                       if o.place_id not in seen and any("park" in t or "protected" in t for t in o.types)]

    async def autocomplete_once(self, text: str) -> list[LocationOption]:
        """One autocomplete query, no park retry (Photon finds parks when the two are raced)."""
        return await self._autocomplete(text)

    async def _autocomplete(self, text: str) -> list[LocationOption]:
        data = await self._get_json("/v1/geocode/autocomplete", {"text": text, "limit": 8},
                                    timeout_s=AUTOCOMPLETE_TIMEOUT_S)
        return self._area_options(data)

    async def reverse_area(self, lat: float, lng: float, area_type: str) -> list[LocationOption]:
        """The areas of this kind ("city", "state", "county", "country") at a point, as autocomplete options."""
        data = await self._get_json("/v1/geocode/reverse", {"lat": lat, "lon": lng, "type": area_type, "limit": 3},
                                    timeout_s=AUTOCOMPLETE_TIMEOUT_S)
        return self._area_options(data)

    async def search_areas(self, text: str, area_type: str) -> list[LocationOption]:
        """Areas of this kind named by the text ("Dallas, Texas, United States"), as autocomplete options."""
        data = await self._get_json("/v1/geocode/search", {"text": text, "type": area_type, "limit": 5},
                                    timeout_s=AUTOCOMPLETE_TIMEOUT_S)
        return self._area_options(data)

    def _area_options(self, data: dict[str, Any]) -> list[LocationOption]:
        options: list[LocationOption] = []
        for feature in data.get("features") or []:
            props = feature.get("properties") or {}
            if not props.get("place_id") or not self._is_area(props):
                continue
            types = [props.get("result_type") or "area", *[c for c in str(props.get("category") or "").split(";") if c]]
            options.append(LocationOption(
                place_id=props["place_id"],
                name=props.get("name") or props.get("city") or props.get("formatted", ""),
                description=props.get("formatted") or props.get("name", ""),
                types=types,
            ))
        return options

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        osm = parse_osm_place_id(place_id)  # picked from Photon autocomplete: the OSM element itself
        params = {"osm_type": osm[0], "osm_id": osm[1]} if osm else {"id": place_id}
        data = await self._get("/v2/place-details", params, missing_ok=True)
        features = (data or {}).get("features") or []
        if not features:
            return None
        feature = features[0]
        props = feature.get("properties") or {}
        if props.get("lat") is None:
            return None
        bounds = parse_bbox(feature.get("bbox"))
        return ResolvedStop(
            index=index,
            query=query,
            name=query or props.get("name") or "",  # as the traveler picked it ("Tokyo", not "東京都")
            place_id=place_id,  # the id the stop was picked by, so a re-run resolves it the same way
            location=LatLng(float(props["lat"]), float(props["lon"])),
            radius_km=haversine_km(*bounds) / 2 if bounds else 0.0,
            viewport=bounds,
            types=list(props.get("categories") or []) + (["area"] if self._is_area(props) else []),
            country_code=(props.get("country_code") or "").lower() or None,
        )

    async def place_details(self, place_id: str) -> Optional[Place]:
        """A specific place (a must-visit) by the id a search returned: its OSM element or a Geoapify id."""
        osm = parse_osm_place_id(place_id)
        params = {"osm_type": osm[0], "osm_id": osm[1]} if osm else {"id": place_id}
        data = await self._get("/v2/place-details", params, missing_ok=True)
        features = (data or {}).get("features") or []
        if not features:
            return None
        place = parse_place(features[0], self._config, allow_untyped=True)
        if place is not None:
            categories = list((features[0].get("properties") or {}).get("categories") or [])
            place.area = matches_any(categories, self._config.must_visit.settlement_categories)
        return place

    async def search_places(
        self, query: str, bounds: Optional[tuple[LatLng, LatLng]], near: Optional[LatLng] = None,
    ) -> list[Place]:
        """Any kind of place named like `query` (geocoding), inside `bounds` when given, else ranked toward
        `near`. The must-visit search's fallback when Photon is unavailable: 2 credits a call.

        Geoapify's plain search prefers areas: "Sagrada Familia" finds two neighborhoods of that name in Manresa
        and not the basilica. So sights and businesses (type=amenity) are asked for too, at the same time, and
        listed first; a place found twice, or named the same within SAME_PLACE_M of one listed already (a metro
        stop named after the sight), is listed once. The other request is autocomplete rather than plain search:
        the picker searches as the traveler types, and plain search matches only whole words ("sydney opera h"
        finds Sydney Hospital, not the Opera House), where autocomplete finishes the last one. Same cost."""
        params: dict[str, Any] = {"text": query, "limit": 10}
        if bounds is not None:
            params["filter"] = rect_filter(bounds)
        elif near is not None:
            params["bias"] = f"proximity:{near.lng},{near.lat}"
        sights, anything = await asyncio.gather(self._get_json("/v1/geocode/search", {**params, "type": "amenity"}),
                                                self._get_json("/v1/geocode/autocomplete", params),
                                                return_exceptions=True)
        if isinstance(sights, BaseException) and isinstance(anything, BaseException):
            raise anything
        places: list[Place] = []
        for data in (sights, anything):
            if isinstance(data, BaseException):
                continue
            for place in self._search_results(data, query):
                if any(p.id == place.id or (_plain(p.name) == _plain(place.name)
                                            and haversine_km(p.location, place.location) * 1000 < SAME_PLACE_M)
                       for p in places):
                    continue
                places.append(place)
        # The two answers together, best match for what was typed first (sights still ahead of the rest on a tie):
        # "sydney opera h" puts Sydney Opera House ahead of the sights that only say Sydney.
        wanted = _plain(query).split()
        places.sort(key=lambda p: -_match_share(p.name, wanted))
        return places

    def _search_results(self, data: dict[str, Any], query: str) -> list[Place]:
        """Places in the answer, best first: the more of the words typed in the name, then the more important
        (Geoapify's rank.importance: "Casa Batllo" puts a furniture shop called CASA before Batlló House)."""
        wanted = _plain(query).split()

        def best_first(feature: dict[str, Any]) -> tuple[float, float]:
            props = feature.get("properties") or {}
            importance = float(((props.get("rank") or {}).get("importance")) or 0.0)
            return (-_match_share(str(props.get("name") or ""), wanted), -importance)

        places: list[Place] = []
        for feature in sorted(data.get("features") or [], key=best_first):
            props = feature.get("properties") or {}
            raw = (props.get("datasource") or {}).get("raw") or {}
            name = text(props.get("name"), raw.get("name"))
            if name is None or props.get("lat") is None or props.get("lon") is None:
                continue
            category = text(props.get("category")) or ""
            osm_type = text(raw.get("osm_type"))
            places.append(Place(
                # The OSM element when Geoapify says which, else its own id (both resolve in place_details).
                id=make_place_id(None, osm_type, raw.get("osm_id"), props.get("place_id") or name)
                if osm_type else text(props.get("place_id")) or make_place_id(None, None, None, name),
                name=name,
                location=LatLng(float(props["lat"]), float(props["lon"])),
                types=tuple(c for c in category.split(";") if c),
                primary_type=category.split(".")[-1] if category else text(props.get("result_type")),
                address=text(props.get("formatted")),
                area=props.get("result_type") in ("city", "county", "state", "country", "postcode")
                or matches_any(category.split(";"), self._config.must_visit.settlement_categories),
            ))
        return places

    async def geocode(self, text: str, near: Optional[LatLng] = None) -> list[dict[str, Any]]:
        """Free-text geocoding (any kind of place), for the app's search box and for stops stored by name."""
        params: dict[str, Any] = {"text": text, "limit": 10}
        if near is not None:
            params["bias"] = f"proximity:{near.lng},{near.lat}"
        data = await self._get_json("/v1/geocode/search", params)
        return list(data.get("features") or [])

    # --- Places ---

    async def search(self, center: LatLng, radius_km: float, categories: list[str], limit: int) -> list[Place]:
        """Named OSM places in these categories within the circle, nearest first."""
        if not categories:
            return []
        params = {"filter": circle_filter(center, radius_km), "bias": f"proximity:{center.lng},{center.lat}",
                  "conditions": "named", "limit": limit}
        try:
            data = await self._get_json("/v2/places", {**params, "categories": ",".join(categories)})
        except UnsupportedCategory as exc:
            # One bad category (a config typo, or one Geoapify renamed) must not cost the whole search.
            logger.error("Geoapify doesn't support category %r; searching without it. Fix sources.geoapify_types.",
                         exc.category)
            return await self.search(center, radius_km, [c for c in categories if c != exc.category], limit)
        places = [parse_place(f, self._config) for f in data.get("features") or []]
        return [p for p in places if p is not None]

    # --- Routing (fallback when Mapbox is unavailable) ---

    async def route(self, stops: list[LatLng], avoid_highways: bool = False) -> Route:
        params: dict[str, Any] = {
            "waypoints": "|".join(f"{p.lat},{p.lng}" for p in stops),
            "mode": "drive",
            "format": "json",
        }
        if avoid_highways:
            params["avoid"] = "highways"
        data = await self._get("/v1/routing", params, missing_ok=True)
        results = (data or {}).get("results") or []
        if not results:
            raise RouteNotDrivable()
        result = results[0]
        legs = [RouteLeg(distance_km=(leg.get("distance") or 0) / 1000, duration_min=(leg.get("time") or 0) / 60)
                for leg in result.get("legs") or []]
        polyline: list[LatLng] = []
        for part in result.get("geometry") or []:
            points = [LatLng(p["lat"], p["lon"]) for p in part]
            polyline += points[1:] if polyline and points and points[0] == polyline[-1] else points
        if len(legs) != len(stops) - 1 or not polyline:
            raise RouteNotDrivable()
        return Route(polyline=polyline, legs=legs)
