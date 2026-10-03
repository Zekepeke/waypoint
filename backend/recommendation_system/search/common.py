"""Pieces shared by destination and road-trip search."""

from __future__ import annotations

import asyncio
import logging
import math
from typing import Callable, Optional

from app.errors import LocationNotAnArea, LocationNotFound, PlacesUnavailable
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, Candidate, LatLng, Place, ResolvedStop, SearchArea
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import GenerateRequest, StopInput

logger = logging.getLogger(__name__)


def effective_styles(request: GenerateRequest, config: RecommenderConfig) -> list[str]:
    """The chosen styles (or the defaults); road trips always add road_trip.always_styles (roadside stops)."""
    styles = request.preferences.styles or list(config.default_styles)
    if request.trip_type == "road_trip":
        styles = list(dict.fromkeys(styles + config.road_trip.always_styles))
    return styles


def road_trip_roles(stop_count: int, round_trip: bool) -> tuple[list[int], list[int], Optional[int]]:
    """(stops in driving order, stopping spots, destination) for a road trip.

    The origin is where the drive starts; the stops in between (and, on a round trip, the last stop
    before heading home) are stopping spots, the only places that get city-style planning; the
    destination is where the drive ends, or None on a round trip (it ends back home).
    """
    order = list(range(stop_count)) + ([0] if round_trip else [])
    spots = list(range(1, stop_count)) if round_trip else list(range(1, stop_count - 1))
    return order, spots, None if round_trip else stop_count - 1


def detour_km(request: GenerateRequest, config: RecommenderConfig) -> float:
    """How far off the route a road-trip stop may be."""
    return request.preferences.detour_km or config.road_trip.detour_km


def activity_types(styles: list[str], config: RecommenderConfig) -> list[str]:
    """Google types to search for activities: the chosen styles' types, minus meal-only types."""
    meal_types = set(config.meal_types())
    types = [t for t in dict.fromkeys(t for s in styles for t in config.style_types(s)) if t not in meal_types]
    if not types:
        types = [t for s in config.default_styles for t in config.style_types(s) if t not in meal_types]
    return types[: config.search.max_types_per_call]


async def resolve_stop(client: PlacesClient, stop: StopInput, index: int, config: RecommenderConfig) -> ResolvedStop:
    """Load the picked place by ID and check it's an area (city, region, park), not a business."""
    resolved = await client.place_area(stop.place_id, index, stop.name)
    if resolved is None:
        raise LocationNotFound()
    if not set(config.search.area_types).intersection(resolved.types):
        raise LocationNotAnArea()
    return resolved


def cover_stop(
    stop: ResolvedStop, first_index: int, styles: list[str], config: RecommenderConfig, buffer_km: float = 0.0,
) -> tuple[list[Bubble], list[SearchArea]]:
    """Fill the stop's area with fixed-size bubbles: one activity search and one meal search per bubble.

    The bubble size comes from the place's own area (search.bubble_*): bigger places get both bigger
    bubbles and more of them. buffer_km widens the area on every side (the surroundings the traveler is
    willing to visit) and adds more bubbles of the same size; it never resizes them.
    Also sets stop.area_bounds (the covered rectangle), stop.radius_km (its half-diagonal) and
    stop.bubble_count."""
    s = config.search
    _, base_ns, base_ew = geo.area_extent(stop.location, stop.viewport, s.min_span_km, s.default_span_km)
    radius = geo.bubble_radius(base_ns, base_ew, s.bubble_reference_span_km, s.bubble_reference_radius_km,
                               s.bubble_size_exponent, s.min_bubble_radius_km, s.max_radius_km)
    center, ns_km, ew_km = mark_area(stop, config, buffer_km)
    centers = geo.hex_bubbles(center, ns_km, ew_km, radius)
    stop.bubble_count = len(centers)

    acts, meals = activity_types(styles, config), config.meal_types()
    bubbles: list[Bubble] = []
    areas: list[SearchArea] = []
    for i, point in enumerate(centers):
        bubble = Bubble(first_index + i, stop.index, point, radius)
        bubbles.append(bubble)
        seg = f"stop:{stop.index}"
        areas.append(SearchArea(point, radius, acts, seg, f"{stop.name} bubble {i} activities", bubble.index))
        areas.append(SearchArea(point, radius, meals, seg, f"{stop.name} bubble {i} meals", bubble.index))
    return bubbles, areas


def mark_area(stop: ResolvedStop, config: RecommenderConfig, buffer_km: float = 0.0) -> tuple[LatLng, float, float]:
    """(center, north-south km, east-west km) of the stop's area: its own bounds widened by buffer_km.
    Sets stop.area_bounds (places outside are dropped) and stop.radius_km (the half-diagonal)."""
    s = config.search
    center, ns_km, ew_km = geo.area_extent(stop.location, stop.viewport, s.min_span_km, s.default_span_km)
    ns_km, ew_km = ns_km + 2 * buffer_km, ew_km + 2 * buffer_km
    stop.radius_km = math.hypot(ns_km, ew_km) / 2
    stop.area_bounds = (geo.offset_km(center, -ns_km / 2, -ew_km / 2), geo.offset_km(center, ns_km / 2, ew_km / 2))
    return center, ns_km, ew_km


def landmark_areas(stop: ResolvedStop, config: RecommenderConfig) -> list[SearchArea]:
    """Text searches for the stop's headline sights ("top tourist attractions in Barcelona"), named
    with what the user typed. They find famous places even between bubbles, and anything they
    return is marked as a landmark for the prominence score."""
    return [
        SearchArea(stop.location, stop.radius_km, [], f"stop:{stop.index}", query.format(name=stop.query),
                   text_query=query.format(name=stop.query))
        for query in config.search.landmark_queries
    ]


def food_areas(stop: ResolvedStop, config: RecommenderConfig) -> list[SearchArea]:
    """Text searches for the food the stop is known for ("best local food in Barcelona"). What they
    return are local picks for meal scoring, and their cuisines define the stop's local cuisine."""
    return [
        SearchArea(stop.location, stop.radius_km, [], f"stop:{stop.index}", query.format(name=stop.query),
                   text_query=query.format(name=stop.query), food=True)
        for query in config.search.food_queries
    ]


def nearest_bubble(place: Place, bubbles: list[Bubble]) -> Optional[int]:
    if not bubbles:
        return None
    return min(bubbles, key=lambda b: geo.haversine_km(place.location, b.center)).index


async def run_searches(client: PlacesClient, areas: list[SearchArea]) -> list[tuple[SearchArea, list[Place]]]:
    """Run every search concurrently; tolerate individual failures, fail only if all of them do."""

    async def one(area: SearchArea) -> Optional[list[Place]]:
        try:
            if area.text_query:
                return await client.search_text(area.text_query, area.center, area.radius_km)
            return await client.search_nearby(area.center, area.radius_km, area.included_types)
        except PlacesUnavailable:
            logger.warning("Search failed for %s", area.label)
            return None

    results = await asyncio.gather(*(one(a) for a in areas))
    if areas and all(r is None for r in results):
        raise PlacesUnavailable()
    return [(area, places) for area, places in zip(areas, results) if places is not None]


class CandidateCollector:
    """Dedupes places by id. `locate` decides where a place sits on the trip (or None to drop it).
    The first sighting wins, so add stop results before corridor results."""

    def __init__(self, locate: Callable[[Place], Optional[Candidate]]) -> None:
        self._locate = locate
        self._by_id: dict[str, Candidate] = {}

    def add(self, place: Place, landmark: bool = False, local_pick: bool = False) -> None:
        existing = self._by_id.get(place.id)
        if existing is not None:
            existing.landmark |= landmark
            existing.local_pick |= local_pick
            return
        if place.business_status not in (None, "OPERATIONAL"):
            return
        candidate = self._locate(place)
        if candidate is not None:
            candidate.landmark = landmark
            candidate.local_pick = local_pick
            self._by_id[place.id] = candidate

    def add_all(self, batches: list[tuple[SearchArea, list[Place]]]) -> None:
        for area, places in batches:
            for place in places:
                self.add(place, landmark=area.text_query is not None and not area.food, local_pick=area.food)

    @property
    def candidates(self) -> list[Candidate]:
        return list(self._by_id.values())


def stop_locator(
    stop: ResolvedStop, bubbles: list[Bubble], config: RecommenderConfig
) -> Callable[[Place], Optional[Candidate]]:
    """Places inside the stop's area, tagged with their bubble; anything outside is dropped.

    The area is the covered rectangle (the place's own bounds plus any buffer), so a neighboring town
    that an edge bubble or a text search reached is left out. Without bounds, a circle of radius_km."""

    def locate(place: Place) -> Optional[Candidate]:
        distance = geo.haversine_km(stop.location, place.location)
        outside = (not geo.within(stop.area_bounds, place.location) if stop.area_bounds is not None
                   else distance > stop.radius_km)
        if outside:
            return None
        return Candidate(
            place=place, category=config.category_of(place.primary_type, place.types), segment=f"stop:{stop.index}",
            stop_index=stop.index, distance_from_center_km=round(distance, 3), area_radius_km=round(stop.radius_km, 3),
            bubble_index=nearest_bubble(place, bubbles),
        )

    return locate
