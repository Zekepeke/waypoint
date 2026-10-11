"""Covers a place's area with a hex grid of fixed-size circles ("bubbles") that leave no gaps."""

from __future__ import annotations

import math
from typing import Optional

from recommendation_system.domain import LatLng
from recommendation_system.geo.distance import haversine_km, offset_km


def area_extent(
    location: LatLng, viewport: Optional[tuple[LatLng, LatLng]], min_span_km: float, default_span_km: float,
    max_span_km: float = math.inf,
) -> tuple[LatLng, float, float]:
    """(center, north-south km, east-west km) of the place's own area; each side at least min_span_km and at
    most max_span_km. A side longer than that is cut to max_span_km around the place's own point, not the
    middle of its bounds: Tokyo's bounds run 1,000 km south to the Ogasawara Islands."""
    if viewport is None:
        return location, default_span_km, default_span_km
    low, high = viewport
    lat, lng = (low.lat + high.lat) / 2, (low.lng + high.lng) / 2
    ns = haversine_km(LatLng(low.lat, lng), LatLng(high.lat, lng))
    ew = haversine_km(LatLng(lat, low.lng), LatLng(lat, high.lng))
    if ns > max_span_km:
        lat, ns = location.lat, max_span_km
    if ew > max_span_km:
        lng, ew = location.lng, max_span_km
    return LatLng(lat, lng), max(min_span_km, ns), max(min_span_km, ew)


def bubble_radius(
    height_km: float, width_km: float, reference_span_km: float, reference_radius_km: float, exponent: float,
    min_km: float, max_km: float,
) -> float:
    """Bubble radius for a place of this size: reference_radius_km for a place reference_span_km across,
    scaled by (span / reference_span) ** exponent, where span is the side of a square of equal area.

    exponent splits growth between size and count. The count grows as span ** (2 * (1 - exponent)), so
    0 = same-size bubbles everywhere (only the count grows), 1 = same count everywhere (only the size
    grows), and 0.5 grows both: a place twice as wide gets bubbles ~1.4x larger and ~2x as many.
    """
    span = math.sqrt(height_km * width_km)
    radius = reference_radius_km * (span / reference_span_km) ** exponent
    return max(min_km, min(radius, max_km))


def _hex_offsets(height_km: float, width_km: float, radius_km: float) -> list[tuple[float, float]]:
    """(north, east) km offsets of circles that together cover the whole rectangle, closest first.

    Neighbors are sqrt(3) * r apart, the tightest hex grid with no gaps between circles (they
    overlap slightly). Every circle whose center is within r of the rectangle is kept, so the
    edges and corners are covered too.
    """
    dx, dy = math.sqrt(3) * radius_km, 1.5 * radius_km
    half_h, half_w = height_km / 2, width_km / 2
    rows = math.ceil((half_h + radius_km) / dy)
    cols = math.ceil((half_w + radius_km) / dx) + 1
    offsets = []
    for row in range(-rows, rows + 1):
        north = row * dy
        shift = dx / 2 if row % 2 else 0.0
        for col in range(-cols, cols + 1):
            east = col * dx + shift
            outside = math.hypot(max(0.0, abs(north) - half_h), max(0.0, abs(east) - half_w))
            if outside < radius_km:
                offsets.append((north, east))
    return sorted(offsets or [(0.0, 0.0)], key=lambda o: math.hypot(*o))


def hex_bubbles(center: LatLng, height_km: float, width_km: float, radius_km: float) -> list[LatLng]:
    """Centers of fixed-size bubbles filling the area, closest to the middle first. No cap: a bigger
    area gets more bubbles of the same size."""
    return [offset_km(center, north, east) for north, east in _hex_offsets(height_km, width_km, radius_km)]
