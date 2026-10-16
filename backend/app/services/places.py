from __future__ import annotations

import asyncio
import logging
from typing import Any, Optional

import httpx

from app.errors import PlacesUnavailable, RouteNotDrivable
from app.schemas.places import PlaceSearchResult, RouteResult, RouteTravelTime, SwapSuggestion
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng, Place, Route
from recommendation_system.geo import encode_polyline, haversine_km
from recommendation_system.places import OpenDataPlacesClient
from recommendation_system.places.http import shared_http

logger = logging.getLogger(__name__)

# Waypoint types offered as swap alternatives when the stop's own type is unknown.
DEFAULT_SWAP_TYPES = ["tourist_attraction", "historical_landmark", "museum", "art_gallery", "park", "observation_deck",
                      "church", "market", "garden"]


def _format_duration(seconds: int) -> str:
    hours, minutes = seconds // 3600, (seconds % 3600) // 60
    if hours > 0:
        return f"{hours}h {minutes}m" if minutes > 0 else f"{hours}h"
    return f"{max(1, minutes)}m"


def _format_miles(meters: float) -> str:
    return f"{meters * 0.000621371:.1f} mi"


class PlacesService:
    """Search, swap suggestions and driving routes for the app, on open data: OpenStreetMap via Geoapify
    (search, places, routing fallback), Wikidata (fame and photos) and Mapbox Directions (routing)."""

    def __init__(
        self,
        geoapify_key: str,
        mapbox_token: str = "",
        client: Optional[httpx.AsyncClient] = None,
        wikipedia_service: Optional[Any] = None,
    ) -> None:
        self.geoapify_key = geoapify_key
        self.mapbox_token = mapbox_token
        self._client = client
        self.wikipedia_service = wikipedia_service

    def is_configured(self) -> bool:
        """True if the Geoapify key (the one required source) is set."""
        return bool(self.geoapify_key and self.geoapify_key.strip())

    def _open_data(self) -> OpenDataPlacesClient:
        """A client over the process's shared connections (or the one injected in tests); never closed here."""
        return OpenDataPlacesClient(geoapify_key=self.geoapify_key, mapbox_token=self.mapbox_token,
                                    http=self._client or shared_http(), owns_http=False)

    async def _photo(self, name: str, lat: Optional[float], lng: Optional[float]) -> Optional[str]:
        if not (self.wikipedia_service and getattr(self.wikipedia_service, "enabled", False)):
            return None
        try:
            loc = (lat, lng) if lat is not None and lng is not None else None
            return await self.wikipedia_service.get_photo_url(query=name, location=loc)
        except Exception:
            return None

    async def search_places(
        self,
        query: str,
        location: Optional[tuple[float, float]] = None,
        radius_meters: int = 50000,
    ) -> list[PlaceSearchResult]:
        """Search for places or cities matching a query string (Geoapify geocoding: OSM data)."""
        if not self.is_configured():
            logger.warning("PlacesService: GEOAPIF_API_KEY is not configured.")
            return []
        near = LatLng(*location) if location else None
        try:
            features = await self._open_data().geoapify.geocode(query, near)
        except PlacesUnavailable:
            return []

        kept = []
        for feature in features:
            props = feature.get("properties") or {}
            lat, lng = props.get("lat"), props.get("lon")
            if near is not None and lat is not None and lng is not None and \
                    haversine_km(near, LatLng(lat, lng)) * 1000 > radius_meters:
                continue
            kept.append((props, props.get("name") or props.get("address_line1") or props.get("formatted") or query))
        photos = await asyncio.gather(*(self._photo(name, props.get("lat"), props.get("lon")) for props, name in kept))
        return [PlaceSearchResult(
            id=props.get("place_id") or "",
            name=name,
            formatted_address=props.get("formatted"),
            latitude=props.get("lat"),
            longitude=props.get("lon"),
            image_url=photo,
            types=[props.get("result_type") or "place", *[c for c in str(props.get("category") or "").split(";") if c]],
            rating=None,  # open data has no ratings
        ) for (props, name), photo in zip(kept, photos)]

    async def get_place_location(self, place_id: str) -> Optional[tuple[float, float]]:
        """(latitude, longitude) for a Geoapify place id. None for unknown ids (including old Google ids)."""
        if not self.is_configured() or not place_id:
            return None
        try:
            stop = await self._open_data().place_area(place_id, 0, place_id)  # cached for a day
        except PlacesUnavailable:
            return None
        return (stop.location.lat, stop.location.lng) if stop else None

    async def get_swap_suggestions(
        self,
        stop_name: str,
        latitude: float,
        longitude: float,
        stop_type: Optional[str] = None,
    ) -> list[SwapSuggestion]:
        """Nearby alternatives for an itinerary stop: same kind of place if known, else sights; the most
        notable (Wikipedia coverage) first."""
        if not self.is_configured():
            return []
        config = get_recommender_config()
        wanted = DEFAULT_SWAP_TYPES
        if stop_type:
            key = stop_type.strip().lower().replace(" ", "_")
            if key in config.categories:
                wanted = config.categories[key].types
            elif key in config.sources.geoapify_types:
                wanted = [key]
        center = LatLng(latitude, longitude)
        try:
            places = await self._open_data().search_nearby(center, 10, wanted)
        except PlacesUnavailable:
            return []

        def rank(place: Place) -> tuple[float, ...]:
            return (-place.notability, -bool(place.opening_periods) - bool(place.website),
                    haversine_km(center, place.location))

        candidates = [p for p in sorted(places, key=rank) if p.name.lower() != stop_name.lower()][:5]

        async def photo(place: Place) -> Optional[str]:
            return place.image_url or await self._photo(place.name, place.location.lat, place.location.lng)

        # Routes and photos for all five at once, not one after another.
        routes, photos = await asyncio.gather(
            asyncio.gather(*(self.calculate_route_travel_time(latitude, longitude, p.location.lat, p.location.lng)
                             for p in candidates)),
            asyncio.gather(*(photo(p) for p in candidates)),
        )
        return [SwapSuggestion(
            id=place.id,
            name=place.name,
            latitude=place.location.lat,
            longitude=place.location.lng,
            image_url=image,
            description=place.summary or place.address,
            travel_time=f"{route.duration_text} away" if route else None,
            match_label=(place.primary_type or "alternative").replace("_", " ").title(),
            rating=None,
        ) for place, route, image in zip(candidates, routes, photos)]

    async def _route(
        self,
        stops: list[tuple[float, float]],
        *,
        raise_on_unroutable: bool = False,
    ) -> Optional[Route]:
        try:
            return await self._open_data().compute_route([LatLng(lat, lng) for lat, lng in stops])
        except RouteNotDrivable:
            if raise_on_unroutable:
                raise
            logger.warning("Route not drivable between stops: %r", stops)
            return None
        except PlacesUnavailable as exc:
            logger.warning("Route unavailable: %r", exc)
            return None

    async def calculate_route_travel_time(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
    ) -> Optional[RouteTravelTime]:
        """Drive time and distance between two locations (Mapbox Directions, Geoapify fallback)."""
        if not self.is_configured():
            return None
        route = await self._route([(origin_lat, origin_lng), (dest_lat, dest_lng)])
        if route is None:
            return None
        meters = round(sum(leg.distance_km for leg in route.legs) * 1000)
        seconds = round(sum(leg.duration_min for leg in route.legs) * 60)
        return RouteTravelTime(
            distance_meters=meters,
            duration_seconds=seconds,
            duration_text=_format_duration(seconds),
            distance_text=_format_miles(meters),
            overview_polyline=encode_polyline(route.polyline),
            points=[{"lat": p.lat, "lng": p.lng} for p in route.polyline],
        )

    async def calculate_multi_stop_route(
        self,
        stops: list[tuple[float, float]],
        *,
        raise_on_unroutable: bool = False,
    ) -> Optional[RouteResult]:
        """Driving route, distance, duration, and polyline across multiple stops."""
        if not self.is_configured() or len(stops) < 2:
            return None
        route = await self._route(stops, raise_on_unroutable=raise_on_unroutable)
        if route is None:
            return None
        meters = round(sum(leg.distance_km for leg in route.legs) * 1000)
        seconds = round(sum(leg.duration_min for leg in route.legs) * 60)
        return RouteResult(
            distance_meters=meters,
            duration_seconds=seconds,
            distance_text=_format_miles(meters),
            duration_text=_format_duration(seconds),
            overview_polyline=encode_polyline(route.polyline),
            points=[{"lat": p.lat, "lng": p.lng} for p in route.polyline],
        )
