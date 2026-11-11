"""A trip's map preview: its stops' points in the order it goes, small enough to keep on the trip document so Browse
Trips can draw every trip's map without reading any plan. Stored as mapPoints when the plan is generated (or, for a
trip planned before, when its plan is next read, or by scripts/backfill_trip_styles.py).

Rounded to about 100 m and at most MAX_POINTS (the ends always kept): it's a sketch of where the trip goes, at city
scale, and a public trip's stops are on its page already.
"""

from __future__ import annotations

from typing import Any

from app.services.trips import drive_order

MAX_POINTS = 12


def map_points(latest: dict[str, Any], round_trip: bool) -> list[dict[str, float]]:
    """[{lat, lng}] for the plan's stops in driving order, from a generation/latest document (its stops and
    routeOrder). [] when it has no stops with a location."""
    stops = latest.get("stops") or []
    located = {}
    for i, stop in enumerate(stops):
        loc = stop.get("location") or {}
        if isinstance(loc.get("lat"), (int, float)) and isinstance(loc.get("lng"), (int, float)):
            located[i] = {"lat": round(float(loc["lat"]), 3), "lng": round(float(loc["lng"]), 3)}
    points = [located[i] for i in drive_order(latest, len(stops), round_trip) if i in located]
    # Consecutive repeats (a destination trip's hub, visited twice in a row) say nothing on a map.
    points = [p for k, p in enumerate(points) if k == 0 or p != points[k - 1]]
    if len(points) > MAX_POINTS:
        step = (len(points) - 1) / (MAX_POINTS - 1)
        points = [points[round(k * step)] for k in range(MAX_POINTS)]
    return points
