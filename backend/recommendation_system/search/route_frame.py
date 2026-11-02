"""A route prepared for fast "how far off the road, and how far along it" questions."""

from __future__ import annotations

from dataclasses import dataclass

from recommendation_system import geo
from recommendation_system.domain import LatLng, Route

COARSE_STEP = 25  # every 25th point of the thinned route (~50 km apart) narrows where to project


@dataclass
class RouteFrame:
    """The route thinned for fast projection, and a scale from polyline km to road km."""

    line: list[LatLng]
    cum: list[float]
    road_per_line_km: float  # the router's leg distances follow the roads; the polyline is a little shorter
    leg_starts_km: list[float]  # road km where each leg begins

    @classmethod
    def build(cls, route: Route, resolution_km: float) -> "RouteFrame":
        line = geo.thin(route.polyline, resolution_km)
        cum = geo.cumulative_km(line)
        road = sum(leg.distance_km for leg in route.legs)
        starts = [0.0]
        for leg in route.legs[:-1]:
            starts.append(starts[-1] + leg.distance_km)
        return cls(line, cum, road / cum[-1] if cum[-1] > 0 else 1.0, starts)

    def locate(self, point: LatLng) -> tuple[float, float]:
        """(km off the route, road km from the start of the trip).

        Projecting onto every segment of a long route is slow, so first find the two nearest coarse
        points (two, in case the road passes by twice) and only project onto the road around them."""
        coarse = range(0, len(self.line), COARSE_STEP)
        nearest = sorted(coarse, key=lambda i: geo.haversine_km(point, self.line[i]))[:2]
        segments = sorted({s for i in nearest
                           for s in range(max(0, i - COARSE_STEP), min(len(self.line) - 1, i + COARSE_STEP))})
        off, along = geo.project_onto_route(point, self.line, self.cum, segments or None)
        return off, along * self.road_per_line_km

    def occurrences(self, point: LatLng, within_km: float, min_gap_km: float) -> list[tuple[float, float]]:
        """(km off the route, road km from the start) for every separate stretch of the route within within_km of the
        point, in route order. A place by a road that is driven twice (out and back, or a shared highway into town)
        has two; stretches closer together than min_gap_km along the route are one. Found like `locate`: the line is
        checked at every COARSE_STEP-th point first, and only the road around the close ones is projected onto."""
        coarse = list(range(0, len(self.line), COARSE_STEP))
        if coarse[-1] != len(self.line) - 1:
            coarse.append(len(self.line) - 1)
        reach = within_km + COARSE_STEP * 2 * 1.5  # the line is thinned to ~2 km: a point can be that far from a coarse one
        close = [geo.haversine_km(point, self.line[i]) <= reach for i in coarse]
        found: list[tuple[float, float]] = []
        run: list[int] = []
        for i, is_close in zip(coarse + [-1], close + [False]):
            if is_close:
                run.append(i)
                continue
            if run:
                segments = range(max(0, run[0] - COARSE_STEP), min(len(self.line) - 1, run[-1] + COARSE_STEP))
                off, along = geo.project_onto_route(point, self.line, self.cum, segments)
                if off <= within_km:
                    found.append((off, along * self.road_per_line_km))
                run = []
        merged: list[tuple[float, float]] = []
        for off, along in sorted(found, key=lambda f: f[1]):
            if merged and along - merged[-1][1] < min_gap_km:
                if off < merged[-1][0]:
                    merged[-1] = (off, along)
                continue
            merged.append((off, along))
        return merged

    def leg_of(self, road_km: float) -> int:
        return max(i for i, start in enumerate(self.leg_starts_km) if start <= road_km + 1e-9)
