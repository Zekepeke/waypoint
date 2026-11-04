"""Excluded places as map areas: everything inside one, and a little around it, stays off the trip."""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from typing import Awaitable, Iterable, Optional, Sequence

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng, Place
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
        if "area" not in found.types:
            # A single place (a sight, a restaurant): only its own grounds, if it has any. Trips saved before
            # activities had their own list (preferences.excludedActivities) kept them here, so one sight left out
            # must not take the streets around it (a town's minimum span and buffer, ~5 km) with it.
            if found.radius_km <= 0:
                return None  # excluded by id and name only
            return ExcludedArea(place.place_id, place.name, found.location, found.radius_km)
        s = config.search
        radius = max(found.radius_km, s.min_span_km / 2) + s.excluded_buffer_km
        return ExcludedArea(place.place_id, place.name, found.location, radius)

    resolved = await asyncio.gather(*(resolve(i, p) for i, p in enumerate(unique)))
    return [a for a in resolved if a is not None]


def in_excluded_area(point: LatLng, areas: Iterable[ExcludedArea], keep_ids: frozenset[str] = frozenset()) -> bool:
    """Whether point lies in an excluded area, ignoring areas whose place is one the traveler chose to visit."""
    return any(a.contains(point) for a in areas if a.place_id not in keep_ids)


@dataclass
class PlacesToAvoid:
    """The traveler's excluded locations, for the places a trip picks by itself (a round trip's destination and way
    home, the cities a long road trip adds on the way, the cities and parks suggested to add): none in or by an
    excluded area, or one excluded by id or name. Its areas may still be being looked up (alongside the search):
    they're waited for only when a pick is made."""

    ids: frozenset[str] = frozenset()
    names: frozenset[str] = frozenset()
    areas: Optional[Awaitable[list[ExcludedArea]]] = None
    _resolved: Optional[list[ExcludedArea]] = field(default=None, repr=False)

    @classmethod
    def of(cls, places: Sequence[StopInput], areas: Optional[Awaitable[list[ExcludedArea]]] = None) -> "PlacesToAvoid":
        return cls(frozenset(p.place_id for p in places if p.place_id),
                   frozenset(p.name.strip().lower() for p in places if p.name), areas)

    async def resolved_areas(self) -> list[ExcludedArea]:
        if self._resolved is None:
            try:
                self._resolved = list(await self.areas) if self.areas is not None else []
            except Exception as exc:  # left out by id and name only
                logger.warning("Couldn't locate excluded places to keep the trip's picks clear of: %r", exc)
                self._resolved = []
        return self._resolved

    def allows(self, place: Place, areas: Iterable[ExcludedArea]) -> bool:
        return not (place.id in self.ids or (place.wikidata or "") in self.ids
                    or place.name.strip().lower() in self.names or in_excluded_area(place.location, areas))

    async def keep(self, places: Sequence[Place]) -> list[Place]:
        """`places` less those the traveler excluded."""
        if not places or not (self.ids or self.names or self.areas is not None):
            return list(places)
        areas = await self.resolved_areas()
        return [p for p in places if self.allows(p, areas)]
