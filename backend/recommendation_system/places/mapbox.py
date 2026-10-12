"""Mapbox Directions: driving routes, with alternatives and an avoid-motorways option (scenic routing).

Free tier: 100,000 requests/month. Up to 25 coordinates per request, which covers limits.max_stops.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system.domain import LatLng, Route, RouteLeg
from recommendation_system.geo import decode_polyline

logger = logging.getLogger(__name__)

DIRECTIONS_URL = "https://api.mapbox.com/directions/v5/mapbox/driving/{coords}"
MAX_COORDINATES = 25


def parse_route(raw: dict[str, Any]) -> Optional[Route]:
    legs = [RouteLeg(distance_km=(leg.get("distance") or 0) / 1000, duration_min=(leg.get("duration") or 0) / 60)
            for leg in raw.get("legs") or []]
    geometry = raw.get("geometry")
    polyline = decode_polyline(geometry, precision=6) if isinstance(geometry, str) and geometry else []
    return Route(polyline=polyline, legs=legs) if legs and polyline else None


class MapboxDirections:
    def __init__(self, token: Optional[str], http: httpx.AsyncClient, limit: asyncio.Semaphore) -> None:
        self._token = token
        self._http = http
        self._limit = limit
        self.request_count = 0

    @property
    def configured(self) -> bool:
        return bool(self._token)

    async def routes(self, stops: list[LatLng], *, alternatives: bool = False,
                     avoid_highways: bool = False) -> list[Route]:
        """Driving routes through the stops in order, best first (with alternatives, up to two more)."""
        if not self._token:
            raise PlacesUnavailable()
        if len(stops) > MAX_COORDINATES:
            raise RouteNotDrivable()
        params: dict[str, Any] = {
            "access_token": self._token,
            "overview": "full",
            "geometries": "polyline6",
            "alternatives": "true" if alternatives else "false",
        }
        if avoid_highways:
            params["exclude"] = "motorway"
        coords = ";".join(f"{p.lng:.6f},{p.lat:.6f}" for p in stops)
        async with self._limit:
            self.request_count += 1
            try:
                res = await self._http.get(DIRECTIONS_URL.format(coords=coords), params=params)
            except httpx.HTTPError as exc:
                logger.warning("Mapbox request failed: %r", exc)
                raise PlacesUnavailable() from exc
        data = res.json() if res.headers.get("content-type", "").startswith("application/json") else {}
        if res.status_code == 200 and data.get("code") == "NoRoute":
            raise RouteNotDrivable()
        if res.status_code != 200 or data.get("code") not in (None, "Ok"):
            if data.get("code") in ("NoRoute", "NoSegment") or (
                res.status_code == 422 and data.get("code") == "InvalidInput"
            ):
                raise RouteNotDrivable()
            logger.warning("Mapbox Directions returned %s: %s", res.status_code, res.text[:300])
            raise PlacesUnavailable()
        routes = [r for r in (parse_route(raw) for raw in data.get("routes") or []) if r is not None]
        return [r for r in routes if len(r.legs) == len(stops) - 1]
