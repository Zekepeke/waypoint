from __future__ import annotations

import logging
from typing import Optional

import httpx

from app.schemas.places import PlaceSearchResult, RouteResult, RouteTravelTime, SwapSuggestion
from recommendation_system.geo import decode_polyline

logger = logging.getLogger(__name__)

PLACES_TEXT_SEARCH_URL = "https://maps.googleapis.com/maps/api/place/textsearch/json"
ROUTES_COMPUTE_URL = "https://routes.googleapis.com/directions/v2:computeRoutes"
PHOTO_URL_TEMPLATE = (
    "https://maps.googleapis.com/maps/api/place/photo?maxwidth=400&photo_reference={ref}&key={key}"
)


class PlacesService:
    """Service wrapping Google Places API and Routes API for Waypoint itinerary building."""

    def __init__(
        self,
        api_key: str,
        client: Optional[httpx.AsyncClient] = None,
        wikipedia_service: Optional[Any] = None,
    ) -> None:
        self.api_key = api_key
        self._client = client
        self.wikipedia_service = wikipedia_service

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        return httpx.AsyncClient(timeout=10.0)

    def is_configured(self) -> bool:
        """Return True if an API key is provided."""
        return bool(self.api_key and self.api_key.strip())

    async def search_places(
        self,
        query: str,
        location: Optional[tuple[float, float]] = None,
        radius_meters: int = 50000,
    ) -> list[PlaceSearchResult]:
        """Search for places or cities matching a query string."""
        if not self.is_configured():
            logger.warning("PlacesService: GOOGLE_MAPS_API_KEY is not configured.")
            return []

        params: dict[str, str | int] = {
            "query": query,
            "key": self.api_key,
        }
        if location:
            params["location"] = f"{location[0]},{location[1]}"
            params["radius"] = radius_meters

        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.get(PLACES_TEXT_SEARCH_URL, params=params)
            if res.status_code != 200:
                logger.error("Places API text search failed with status %d: %s", res.status_code, res.text)
                return []

            data = res.json()
            results: list[PlaceSearchResult] = []
            for item in data.get("results", []):
                place_id = item.get("place_id") or ""
                name = item.get("name") or ""
                geom = item.get("geometry", {}).get("location", {})
                lat = geom.get("lat")
                lng = geom.get("lng")

                photos = item.get("photos", [])
                photo_ref = photos[0].get("photo_reference") if photos else None
                image_url = (
                    PHOTO_URL_TEMPLATE.format(ref=photo_ref, key=self.api_key)
                    if photo_ref
                    else None
                )
                if not image_url and self.wikipedia_service and getattr(self.wikipedia_service, "enabled", False):
                    try:
                        loc = (lat, lng) if lat is not None and lng is not None else None
                        image_url = await self.wikipedia_service.get_photo_url(query=name, location=loc)
                    except Exception:
                        pass

                results.append(
                    PlaceSearchResult(
                        id=place_id,
                        name=name,
                        formatted_address=item.get("formatted_address"),
                        latitude=lat,
                        longitude=lng,
                        image_url=image_url,
                        types=item.get("types", []),
                        rating=item.get("rating"),
                    )
                )
            return results
        except Exception as exc:
            logger.exception("PlacesService.search_places error: %s", exc)
            return []
        finally:
            if should_close:
                await client.aclose()

    async def get_place_location(self, place_id: str) -> Optional[tuple[float, float]]:
        """Get (latitude, longitude) coordinates for a Google Place ID."""
        if not self.is_configured() or not place_id:
            return None
        headers = {
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "location",
        }
        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.get(f"https://places.googleapis.com/v1/places/{place_id}", headers=headers)
            if res.status_code == 200:
                loc = res.json().get("location", {})
                lat = loc.get("latitude")
                lng = loc.get("longitude")
                if lat is not None and lng is not None:
                    return (float(lat), float(lng))
            # Fallback to legacy Place Details
            res_legacy = await client.get(
                "https://maps.googleapis.com/maps/api/place/details/json",
                params={"place_id": place_id, "fields": "geometry", "key": self.api_key},
            )
            if res_legacy.status_code == 200:
                geom = res_legacy.json().get("result", {}).get("geometry", {}).get("location", {})
                lat = geom.get("lat")
                lng = geom.get("lng")
                if lat is not None and lng is not None:
                    return (float(lat), float(lng))
            return None
        except Exception as exc:
            logger.warning("PlacesService.get_place_location error: %s", exc)
            return None
        finally:
            if should_close:
                await client.aclose()

    async def get_swap_suggestions(
        self,
        stop_name: str,
        latitude: float,
        longitude: float,
        stop_type: Optional[str] = None,
    ) -> list[SwapSuggestion]:
        """Search nearby alternatives for an itinerary stop to offer swap options."""
        query = f"top attractions near {stop_name}" if not stop_type else f"{stop_type} near {stop_name}"
        places = await self.search_places(query=query, location=(latitude, longitude), radius_meters=60000)

        suggestions: list[SwapSuggestion] = []
        for place in places[:5]:
            # Skip if it's the exact same place
            if place.name.lower() == stop_name.lower():
                continue

            # Estimate travel time string if lat/lng are available
            travel_time_str: Optional[str] = None
            if place.latitude is not None and place.longitude is not None:
                # Rough estimate or compute via Routes API
                route = await self.calculate_route_travel_time(
                    origin_lat=latitude,
                    origin_lng=longitude,
                    dest_lat=place.latitude,
                    dest_lng=place.longitude,
                )
                if route:
                    travel_time_str = f"{route.duration_text} away"

            label = "Alternative"
            if place.types:
                primary_type = place.types[0].replace("_", " ").title()
                label = f"{primary_type}"

            suggestions.append(
                SwapSuggestion(
                    id=place.id,
                    name=place.name,
                    latitude=place.latitude,
                    longitude=place.longitude,
                    image_url=place.image_url,
                    description=place.formatted_address,
                    travel_time=travel_time_str,
                    match_label=label,
                    rating=place.rating,
                )
            )

        return suggestions

    async def calculate_route_travel_time(
        self,
        origin_lat: float,
        origin_lng: float,
        dest_lat: float,
        dest_lng: float,
    ) -> Optional[RouteTravelTime]:
        """Calculate drive time and distance between two locations using Routes API."""
        if not self.is_configured():
            return None

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline",
        }
        body = {
            "origin": {
                "location": {
                    "latLng": {"latitude": origin_lat, "longitude": origin_lng}
                }
            },
            "destination": {
                "location": {
                    "latLng": {"latitude": dest_lat, "longitude": dest_lng}
                }
            },
            "travelMode": "DRIVE",
        }

        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.post(ROUTES_COMPUTE_URL, headers=headers, json=body)
            if res.status_code != 200:
                logger.error("Routes API computeRoutes failed with %d: %s", res.status_code, res.text)
                return None

            data = res.json()
            routes = data.get("routes", [])
            if not routes:
                return None

            first_route = routes[0]
            distance_meters = first_route.get("distanceMeters", 0)
            duration_raw = first_route.get("duration", "0s")  # e.g. "3600s"
            duration_seconds = int(duration_raw.rstrip("s")) if duration_raw.endswith("s") else 0

            # Format human readable duration and distance
            hours = duration_seconds // 3600
            minutes = (duration_seconds % 3600) // 60
            if hours > 0:
                duration_text = f"{hours}h {minutes}m" if minutes > 0 else f"{hours}h"
            else:
                duration_text = f"{max(1, minutes)}m"

            miles = distance_meters * 0.000621371
            distance_text = f"{miles:.1f} mi"

            encoded = (first_route.get("polyline") or {}).get("encodedPolyline")
            points: list[dict[str, float]] = []
            if encoded:
                points = [{"lat": p.lat, "lng": p.lng} for p in decode_polyline(encoded)]

            return RouteTravelTime(
                distance_meters=distance_meters,
                duration_seconds=duration_seconds,
                duration_text=duration_text,
                distance_text=distance_text,
                overview_polyline=encoded,
                points=points,
            )
        except Exception as exc:
            logger.exception("PlacesService.calculate_route_travel_time error: %s", exc)
            return None
        finally:
            if should_close:
                await client.aclose()

    async def calculate_multi_stop_route(
        self,
        stops: list[tuple[float, float]],
    ) -> Optional[RouteResult]:
        """Compute driving route, distance, duration, and polyline across multiple stops."""
        if not self.is_configured() or len(stops) < 2:
            return None

        headers = {
            "Content-Type": "application/json",
            "X-Goog-Api-Key": self.api_key,
            "X-Goog-FieldMask": "routes.distanceMeters,routes.duration,routes.polyline.encodedPolyline",
        }
        body = {
            "origin": {
                "location": {
                    "latLng": {"latitude": stops[0][0], "longitude": stops[0][1]}
                }
            },
            "destination": {
                "location": {
                    "latLng": {"latitude": stops[-1][0], "longitude": stops[-1][1]}
                }
            },
            "intermediates": [
                {
                    "location": {
                        "latLng": {"latitude": s[0], "longitude": s[1]}
                    }
                }
                for s in stops[1:-1]
            ],
            "travelMode": "DRIVE",
        }

        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.post(ROUTES_COMPUTE_URL, headers=headers, json=body)
            if res.status_code != 200:
                logger.error("Routes API computeRoutes failed with %d: %s", res.status_code, res.text)
                return None

            data = res.json()
            routes = data.get("routes", [])
            if not routes:
                return None

            first_route = routes[0]
            distance_meters = first_route.get("distanceMeters", 0)
            duration_raw = first_route.get("duration", "0s")
            duration_seconds = int(duration_raw.rstrip("s")) if duration_raw.endswith("s") else 0

            hours = duration_seconds // 3600
            minutes = (duration_seconds % 3600) // 60
            if hours > 0:
                duration_text = f"{hours}h {minutes}m" if minutes > 0 else f"{hours}h"
            else:
                duration_text = f"{max(1, minutes)}m"

            miles = distance_meters * 0.000621371
            distance_text = f"{miles:.1f} mi"

            encoded = (first_route.get("polyline") or {}).get("encodedPolyline")
            points: list[dict[str, float]] = []
            if encoded:
                points = [{"lat": p.lat, "lng": p.lng} for p in decode_polyline(encoded)]

            return RouteResult(
                distance_meters=distance_meters,
                duration_seconds=duration_seconds,
                distance_text=distance_text,
                duration_text=duration_text,
                overview_polyline=encoded,
                points=points,
            )
        except Exception as exc:
            logger.exception("PlacesService.calculate_multi_stop_route error: %s", exc)
            return None
        finally:
            if should_close:
                await client.aclose()
