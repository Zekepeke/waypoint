"""Excluded places as map areas: everything inside one, and a little around it, stays off the trip."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from typing import Iterable, Optional

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import StopInput

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class ExcludedArea:
    place_id: str
    name: str
    center: LatLng
    radius_km: float

    def contains(self, point: LatLng) -> bool:
        return geo.haversine_km(self.center, point) <= self.radius_km


async def resolve_excluded_areas(
    places: Iterable[StopInput], client: PlacesClient, config: RecommenderConfig,
) -> list[ExcludedArea]:
    """Each excluded place's circle: its own bounds (at least search.min_span_km across) plus
    search.excluded_buffer_km around. One that can't be loaded is skipped (it is still excluded by ID and name)."""
    unique = list({p.place_id: p for p in places if p.place_id}.values())

    async def resolve(index: int, place: StopInput) -> Optional[ExcludedArea]:
        try:
            found = await client.place_area(place.place_id, -1 - index, place.name)
        except Exception as exc:
            logger.warning("Couldn't locate excluded place %s: %r", place.place_id, exc)
            return None
        if found is None:
            return None
        s = config.search
        radius = max(found.radius_km, s.min_span_km / 2) + s.excluded_buffer_km
        return ExcludedArea(place.place_id, place.name, found.location, radius)

    resolved = await asyncio.gather(*(resolve(i, p) for i, p in enumerate(unique)))
    return [a for a in resolved if a is not None]


def in_excluded_area(point: LatLng, areas: Iterable[ExcludedArea], keep_ids: frozenset[str] = frozenset()) -> bool:
    """Whether point lies in an excluded area, ignoring areas whose place is one the traveler chose to visit."""
    return any(a.contains(point) for a in areas if a.place_id not in keep_ids)
