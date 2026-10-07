"""Real PlacesClient: Places API (New) Text/Nearby Search + Routes API, over httpx."""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system.config import RecommenderConfig, get_recommender_config, get_recommender_settings
from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route, RouteLeg
from recommendation_system.geo import decode_polyline, haversine_km
from recommendation_system.places.parsing import (
    PLACE_FIELD_MASK,
    circle,
    duration_min,
    parse_place,
    parse_viewport,
    waypoint,
)

logger = logging.getLogger(__name__)


class PlacesNotFound(Exception):
    """Google doesn't know this place ID."""

PLACES_URL = "https://places.googleapis.com/v1/places"
ROUTES_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"


class GooglePlacesClient:
    """Use as `async with GooglePlacesClient() as client:`."""

    def __init__(
        self,
        api_key: Optional[str] = None,
        config: Optional[RecommenderConfig] = None,
        http: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self._config = config or get_recommender_config()
        self._api_key = api_key if api_key is not None else get_recommender_settings().google_maps_api_key
        self._http = http or httpx.AsyncClient(timeout=self._config.search.timeout_s)
        self._limit = asyncio.Semaphore(self._config.search.concurrency)
        self.request_count = 0

    async def __aenter__(self) -> "GooglePlacesClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self._http.aclose()

    async def _post(self, url: str, body: dict[str, Any], field_mask: str) -> dict[str, Any]:
        if not self._api_key:
            logger.error("GOOGLE_MAPS_API_KEY is not set")
            raise PlacesUnavailable()
        headers = {"X-Goog-Api-Key": self._api_key, "X-Goog-FieldMask": field_mask}
        async with self._limit:
            self.request_count += 1
            try:
                res = await self._http.post(url, json=body, headers=headers)
            except httpx.HTTPError as exc:
                logger.warning("Google API request failed: %r", exc)
                raise PlacesUnavailable() from exc
        if res.status_code != 200:
            logger.warning("Google API %s returned %s: %s", url, res.status_code, res.text[:500])
            raise PlacesUnavailable()
        return res.json()

    async def autocomplete(self, text: str) -> list[LocationOption]:
        """Places Autocomplete, keeping only predictions whose types are areas (search.area_types),
        so "Barcelona" offers the city and drops the stadium, the airport and the football club."""
        data = await self._post(f"{PLACES_URL}:autocomplete", {"input": text}, "*")
        area_types = set(self._config.search.area_types)
        options = []
        for suggestion in data.get("suggestions") or []:
            prediction = suggestion.get("placePrediction")
            if not prediction or not area_types.intersection(prediction.get("types") or []):
                continue
            structured = prediction.get("structuredFormat") or {}
            full = (prediction.get("text") or {}).get("text", "")
            options.append(LocationOption(
                place_id=prediction["placeId"],
                name=(structured.get("mainText") or {}).get("text") or full,
                description=full,
                types=list(prediction.get("types") or []),
            ))
        return options

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        try:
            raw = await self._get_place(place_id)
        except PlacesNotFound:
            return None
        bounds = parse_viewport(raw.get("viewport"))
        return ResolvedStop(
            index=index,
            query=query,
            name=(raw.get("displayName") or {}).get("text") or query,
            place_id=raw.get("id", place_id),
            location=LatLng(raw["location"]["latitude"], raw["location"]["longitude"]),
            radius_km=haversine_km(*bounds) / 2 if bounds else 0.0,
            viewport=bounds,
            types=list(raw.get("types") or []),
        )

    async def _get_place(self, place_id: str) -> dict[str, Any]:
        if not self._api_key:
            logger.error("GOOGLE_MAPS_API_KEY is not set")
            raise PlacesUnavailable()
        headers = {"X-Goog-Api-Key": self._api_key, "X-Goog-FieldMask": "id,displayName,location,viewport,types"}
        async with self._limit:
            self.request_count += 1
            try:
                res = await self._http.get(f"{PLACES_URL}/{place_id}", headers=headers)
            except httpx.HTTPError as exc:
                logger.warning("Google API request failed: %r", exc)
                raise PlacesUnavailable() from exc
        if res.status_code in (400, 404):
            raise PlacesNotFound()
        if res.status_code != 200:
            logger.warning("Place Details returned %s: %s", res.status_code, res.text[:500])
            raise PlacesUnavailable()
        return res.json()

    async def search_text(self, query: str, center: LatLng, radius_km: float) -> list[Place]:
        body = {
            "textQuery": query,
            "pageSize": self._config.search.max_results_per_call,
            "locationBias": circle(center, min(radius_km, self._config.search.max_radius_km)),
        }
        data = await self._post(f"{PLACES_URL}:searchText", body, PLACE_FIELD_MASK)
        return [parse_place(raw) for raw in data.get("places") or [] if raw.get("id")]

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        search = self._config.search
        body = {
            "includedTypes": included_types[: search.max_types_per_call],
            "maxResultCount": search.max_results_per_call,
            "rankPreference": "POPULARITY",
            "locationRestriction": circle(center, min(radius_km, search.max_radius_km)),
        }
        data = await self._post(f"{PLACES_URL}:searchNearby", body, PLACE_FIELD_MASK)
        return [parse_place(raw) for raw in data.get("places") or [] if raw.get("id")]

    async def compute_route(self, stops: list[LatLng]) -> Route:
        body = {
            "origin": waypoint(stops[0]),
            "destination": waypoint(stops[-1]),
            "intermediates": [waypoint(p) for p in stops[1:-1]],
            "travelMode": "DRIVE",
        }
        data = await self._post(ROUTES_URL, body, ROUTE_FIELD_MASK)
        routes = [r for r in (_parse_route(raw) for raw in data.get("routes") or []) if r is not None]
        if not routes or len(routes[0].legs) != len(stops) - 1:
            raise RouteNotDrivable()
        return routes[0]

    async def compute_leg_routes(
        self, origin: LatLng, destination: LatLng, *, alternatives: bool = False, avoid_highways: bool = False
    ) -> list[Route]:
        """One leg's driving routes: Google's best first, then its alternatives (Routes only offers
        alternatives without intermediate stops, hence one leg at a time)."""
        body: dict[str, Any] = {
            "origin": waypoint(origin),
            "destination": waypoint(destination),
            "travelMode": "DRIVE",
            "computeAlternativeRoutes": alternatives,
        }
        if avoid_highways:
            body["routeModifiers"] = {"avoidHighways": True}
        data = await self._post(ROUTES_URL, body, ROUTE_FIELD_MASK)
        return [r for r in (_parse_route(raw) for raw in data.get("routes") or []) if r is not None and len(r.legs) == 1]


ROUTE_FIELD_MASK = "routes.polyline.encodedPolyline,routes.legs.distanceMeters,routes.legs.duration"


def _parse_route(raw: dict[str, Any]) -> Optional[Route]:
    legs = [
        RouteLeg(distance_km=leg.get("distanceMeters", 0) / 1000, duration_min=duration_min(leg.get("duration")))
        for leg in raw.get("legs") or []
    ]
    encoded = (raw.get("polyline") or {}).get("encodedPolyline")
    polyline = decode_polyline(encoded) if encoded else []
    return Route(polyline=polyline, legs=legs) if legs and polyline else None
