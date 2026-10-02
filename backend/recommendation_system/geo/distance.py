"""Point-to-point distances in km; accurate enough at city and route scale without a GIS dependency."""

from __future__ import annotations

import math

from recommendation_system.domain import LatLng

EARTH_RADIUS_KM = 6371.0088


def haversine_km(a: LatLng, b: LatLng) -> float:
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlng = math.radians(b.lng - a.lng)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlng / 2) ** 2
    return 2 * EARTH_RADIUS_KM * math.asin(min(1.0, math.sqrt(h)))


def within(bounds: tuple[LatLng, LatLng], point: LatLng) -> bool:
    """Whether point lies inside the (southwest, northeast) rectangle."""
    low, high = bounds
    return low.lat <= point.lat <= high.lat and low.lng <= point.lng <= high.lng


def offset_km(origin: LatLng, north_km: float, east_km: float) -> LatLng:
    lat = origin.lat + math.degrees(north_km / EARTH_RADIUS_KM)
    lng = origin.lng + math.degrees(east_km / (EARTH_RADIUS_KM * math.cos(math.radians(origin.lat))))
    return LatLng(lat, lng)
