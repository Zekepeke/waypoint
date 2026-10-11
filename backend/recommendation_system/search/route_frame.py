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

    def leg_of(self, road_km: float) -> int:
        return max(i for i, start in enumerate(self.leg_starts_km) if start <= road_km + 1e-9)
