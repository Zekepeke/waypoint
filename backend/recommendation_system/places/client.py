"""The interface the rest of the package uses for place data.

Implemented by places/opendata.py (real APIs: OpenStreetMap via Geoapify, Wikipedia, Mapbox)
and tests/fakes/places.py (offline).
"""

from __future__ import annotations

from typing import Optional, Protocol

from recommendation_system.domain import LatLng, LocationOption, Place, ResolvedStop, Route


class PlacesClient(Protocol):
    request_count: int

    async def autocomplete(self, text: str) -> list[LocationOption]:
        """Verified places matching partial input. Only areas (cities, regions, parks...), never businesses."""
        ...

    async def place_area(self, place_id: str, index: int, query: str) -> Optional[ResolvedStop]:
        """Load a picked place by ID: its location, bounds and types. None if the ID is unknown."""
        ...

    async def search_landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        """The area's notable places (sights, and famous restaurants), most famous first."""
        ...

    async def search_nearby(self, center: LatLng, radius_km: float, included_types: list[str]) -> list[Place]:
        """Places of these Waypoint types in the circle."""
        ...

    async def compute_route(self, stops: list[LatLng]) -> Route:
        """Driving route through stops in order."""
        ...

    async def compute_leg_routes(
        self, origin: LatLng, destination: LatLng, *, alternatives: bool = False, avoid_highways: bool = False
    ) -> list[Route]:
        """One leg's driving routes, best first; with alternatives, the router's other options too."""
        ...
