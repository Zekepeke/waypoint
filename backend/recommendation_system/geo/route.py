"""Polyline helpers: decode, thin, walk along, and project points onto a route."""

from __future__ import annotations

import math
from typing import Iterable, Optional, Sequence

from recommendation_system.domain import LatLng
from recommendation_system.geo.distance import EARTH_RADIUS_KM, haversine_km


def decode_polyline(encoded: str, precision: int = 5) -> list[LatLng]:
    """The encoded polyline algorithm format: precision 5 by default, 6 for Mapbox's polyline6."""
    factor = 10 ** precision
    points: list[LatLng] = []
    index = lat = lng = 0
    while index < len(encoded):
        deltas = []
        for _ in range(2):
            shift = result = 0
            while True:
                byte = ord(encoded[index]) - 63
                index += 1
                result |= (byte & 0x1F) << shift
                shift += 5
                if byte < 0x20:
                    break
            deltas.append(~(result >> 1) if result & 1 else result >> 1)
        lat += deltas[0]
        lng += deltas[1]
        points.append(LatLng(lat / factor, lng / factor))
    return points


def encode_polyline(points: Sequence[LatLng], precision: int = 5) -> str:
    """Inverse of decode_polyline."""
    factor = 10 ** precision
    out: list[str] = []
    prev_lat = prev_lng = 0
    for point in points:
        lat, lng = round(point.lat * factor), round(point.lng * factor)
        for delta in (lat - prev_lat, lng - prev_lng):
            value = ~(delta << 1) if delta < 0 else delta << 1
            while value >= 0x20:
                out.append(chr((0x20 | (value & 0x1F)) + 63))
                value >>= 5
            out.append(chr(value + 63))
        prev_lat, prev_lng = lat, lng
    return "".join(out)


def thin(points: Sequence[LatLng], min_spacing_km: float) -> list[LatLng]:
    """Drop points closer than min_spacing_km to the last kept one (always keeps both ends)."""
    if len(points) <= 2:
        return list(points)
    kept = [points[0]]
    for point in points[1:-1]:
        if haversine_km(kept[-1], point) >= min_spacing_km:
            kept.append(point)
    kept.append(points[-1])
    return kept


def cumulative_km(points: Sequence[LatLng]) -> list[float]:
    total = 0.0
    out = [0.0]
    for a, b in zip(points, points[1:]):
        total += haversine_km(a, b)
        out.append(total)
    return out


def sample_along(points: Sequence[LatLng], interval_km: float) -> list[tuple[LatLng, float]]:
    """Points every interval_km along the polyline (starting interval_km in), with their along-route km."""
    cum = cumulative_km(points)
    samples: list[tuple[LatLng, float]] = []
    target = interval_km
    for i in range(1, len(points)):
        while target <= cum[i]:
            seg = cum[i] - cum[i - 1]
            t = 0.0 if seg == 0 else (target - cum[i - 1]) / seg
            a, b = points[i - 1], points[i]
            samples.append((LatLng(a.lat + (b.lat - a.lat) * t, a.lng + (b.lng - a.lng) * t), target))
            target += interval_km
    return samples


def project_onto_route(
    point: LatLng, points: Sequence[LatLng], cum: Sequence[float], segments: Optional[Iterable[int]] = None
) -> tuple[float, float]:
    """(distance from route km, along-route km of the closest point on it). `segments` limits the search
    to those segment indices (segment i runs from points[i] to points[i + 1])."""
    best_dist = math.inf
    best_along = 0.0
    cos_lat = math.cos(math.radians(point.lat))
    # Local equirectangular plane centered on the point (which sits at 0, 0):
    # accurate for the short distances that matter.
    for i in (range(len(points) - 1) if segments is None else segments):
        a, b = points[i], points[i + 1]
        ax = math.radians(a.lng - point.lng) * cos_lat * EARTH_RADIUS_KM
        ay = math.radians(a.lat - point.lat) * EARTH_RADIUS_KM
        bx = math.radians(b.lng - point.lng) * cos_lat * EARTH_RADIUS_KM
        by = math.radians(b.lat - point.lat) * EARTH_RADIUS_KM
        dx, dy = bx - ax, by - ay
        seg_sq = dx * dx + dy * dy
        t = 0.0 if seg_sq == 0 else max(0.0, min(1.0, (-ax * dx - ay * dy) / seg_sq))
        dist = math.hypot(ax + t * dx, ay + t * dy)
        if dist < best_dist:
            best_dist = dist
            best_along = cum[i] + t * (cum[i + 1] - cum[i])
    return best_dist, best_along
