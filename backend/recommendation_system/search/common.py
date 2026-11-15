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
from recommendation_system.places.unsuitable import unsuitable_candidate
from recommendation_system.schemas import GenerateRequest, StopInput
from recommendation_system.schemas.common import TripType

logger = logging.getLogger(__name__)


def effective_styles(request: GenerateRequest, config: RecommenderConfig) -> list[str]:
    """The chosen styles (or the defaults); road trips always add road_trip.always_styles (roadside stops)."""
    styles = request.preferences.styles or list(config.default_styles)
    if request.trip_type == "road_trip":
        styles = list(dict.fromkeys(styles + config.road_trip.always_styles))
    excluded = set(request.excluded_styles) | set(request.preferences.excluded_styles)
    return [s for s in styles if s not in excluded]


def road_trip_roles(stop_count: int, round_trip: bool) -> tuple[list[int], list[int], Optional[int]]:
    """(stops in driving order, stopping spots, destination) for a road trip.

    The origin is where the drive starts; the stops in between (and, on a round trip, the last stop
    before heading home) are stopping spots, the only places that get city-style planning; the
    destination is where the drive ends, or None on a round trip (it ends back home).
    """
    order = list(range(stop_count)) + ([0] if round_trip else [])
    spots = list(range(1, stop_count)) if round_trip else list(range(1, stop_count - 1))
    return order, spots, None if round_trip else stop_count - 1


def off_path_km(trip_type: TripType, detour_km: Optional[float], config: RecommenderConfig) -> float:
    """How far off the trip the traveler is willing to go (preferences.detourKm, else off_path's default): off
    the route on a road trip, past the destination's bounds on a destination trip."""
    return config.off_path.of(trip_type).default_km if detour_km is None else detour_km


def must_visit_range_km(request: GenerateRequest, config: RecommenderConfig) -> float:
    """How far off the trip its must-visits may be: detourKm, or the wider range they were picked under when the
    traveler has since narrowed it (preferences.mustVisitDetourKm), so narrowing never drops one."""
    detour = off_path_km(request.trip_type, request.preferences.detour_km, config)
    picked_under = request.preferences.must_visit_detour_km
    return detour if picked_under is None else max(detour, picked_under)


def activity_types(
    styles: list[str], config: RecommenderConfig, excluded_styles: Optional[list[str]] = None
) -> list[str]:
    """Waypoint types to search for activities: chosen styles first, then default styles, minus meals and excluded."""
    meal_types = set(config.meal_types())
    excluded_set = set(excluded_styles or [])
    excluded_types = set(t for s in excluded_set for t in config.style_types(s))

    preferred_types = [
        t for s in styles if s not in excluded_set
        for t in config.style_types(s)
        if t not in meal_types and t not in excluded_types
    ]
    fallback_types = [
        t for s in config.default_styles if s not in excluded_set
        for t in config.style_types(s)
        if t not in meal_types and t not in excluded_types and t not in preferred_types
    ]
    types = list(dict.fromkeys(preferred_types + fallback_types))
    return types[: config.search.max_types_per_call]


async def resolve_stop(client: PlacesClient, stop: StopInput, index: int, config: RecommenderConfig) -> ResolvedStop:
    """Load the picked place by ID and check it's an area (city, region, park), not a business."""
    resolved = await client.place_area(stop.place_id, index, stop.name)
    if resolved is None:
        raise LocationNotFound()
    if "area" not in resolved.types:  # the client marks places matching search.area_types / area_categories
        raise LocationNotAnArea()
    return resolved


def cover_stop(
    stop: ResolvedStop,
    first_index: int,
    styles: list[str],
    config: RecommenderConfig,
    buffer_km: float = 0.0,
    excluded_styles: Optional[list[str]] = None,
    max_bubbles: Optional[int] = None,
) -> tuple[list[Bubble], list[SearchArea]]:
    """Fill the stop's area with fixed-size bubbles: one search per bubble, for things to do and places to eat.

    The bubble size comes from the place's own area (search.bubble_*): bigger places get both bigger
    bubbles and more of them, up to search.max_bubbles_per_stop, past which bubbles only grow (and past
    max_radius_km, only the bubbles nearest the place's own point are kept). buffer_km widens the area on every
    side (the surroundings the traveler is willing to visit) and adds more bubbles of the same size; it never
    resizes them. max_bubbles: a smaller budget than search.max_bubbles_per_stop (a lighter search).
    Also sets stop.area_bounds (the covered rectangle), stop.radius_km (its half-diagonal) and
    stop.bubble_count."""
    s = config.search
    budget = min(s.max_bubbles_per_stop, max_bubbles) if max_bubbles else s.max_bubbles_per_stop
    _, base_ns, base_ew = geo.area_extent(stop.location, stop.viewport, s.min_span_km, s.default_span_km,
                                         s.max_span_km)
    radius = geo.bubble_radius(base_ns, base_ew, s.bubble_reference_span_km, s.bubble_reference_radius_km,
                               s.bubble_size_exponent, s.min_bubble_radius_km, s.max_radius_km)
    center, ns_km, ew_km = mark_area(stop, config, buffer_km)
    centers = geo.hex_bubbles(center, ns_km, ew_km, radius)
    # Speed budget: a big place gets bigger bubbles rather than more of them (each is a search).
    while len(centers) > budget and radius < s.max_radius_km:
        radius = min(radius * 1.15, s.max_radius_km)
        centers = geo.hex_bubbles(center, ns_km, ew_km, radius)
    # Still too many (a region wider than max_bubbles_per_stop bubbles of max_radius_km): the ones nearest the
    # place's own point. Every search costs quota, and searches past the deadline are thrown away anyway.
    centers = sorted(centers, key=lambda p: geo.haversine_km(p, stop.location))[:budget]
    stop.bubble_count = len(centers)

    acts, meals = activity_types(styles, config, excluded_styles), config.meal_types()
    bubbles: list[Bubble] = []
    areas: list[SearchArea] = []
    for i, point in enumerate(centers):
        bubble = Bubble(first_index + i, stop.index, point, radius)
        bubbles.append(bubble)
        seg = f"stop:{stop.index}"
        # Things to do and places to eat in one request (search_nearby splits them back out if one crowds the other).
        areas.append(SearchArea(point, radius, [*acts, *(m for m in meals if m not in acts)], seg,
                                f"{stop.name} bubble {i}", bubble.index))
    return bubbles, areas


def mark_area(stop: ResolvedStop, config: RecommenderConfig, buffer_km: float = 0.0) -> tuple[LatLng, float, float]:
    """(center, north-south km, east-west km) of the stop's area: its own bounds widened by buffer_km.
    Sets stop.area_bounds (places outside are dropped) and stop.radius_km (the half-diagonal)."""
    s = config.search
    center, ns_km, ew_km = geo.area_extent(stop.location, stop.viewport, s.min_span_km, s.default_span_km,
                                         s.max_span_km)
    ns_km, ew_km = ns_km + 2 * buffer_km, ew_km + 2 * buffer_km
    stop.radius_km = math.hypot(ns_km, ew_km) / 2
    stop.area_bounds = (geo.offset_km(center, -ns_km / 2, -ew_km / 2), geo.offset_km(center, ns_km / 2, ew_km / 2))
    return center, ns_km, ew_km


def landmark_areas(stop: ResolvedStop, config: RecommenderConfig, center_only: bool = False) -> list[SearchArea]:
    """Landmark searches over the stop's covered area (call after mark_area or cover_stop): the notable
    places Wikipedia knows there. The first is at the place's own center (where its sights cluster; the
    middle of its bounds can be out in a harbor or a suburb), the rest on a grid of search.landmark_radius_km
    circles over the area, nearest the center first, at most search.max_landmark_searches_per_stop in all.
    They find famous places a bubble's result cap cut off, and anything they return is marked as a landmark
    for the prominence score."""
    radius = config.search.landmark_radius_km
    centers = [stop.location]
    if stop.area_bounds is not None and not center_only:
        sw, ne = stop.area_bounds
        ns_km = geo.haversine_km(sw, LatLng(ne.lat, sw.lng))
        ew_km = geo.haversine_km(LatLng(stop.location.lat, sw.lng), LatLng(stop.location.lat, ne.lng))
        middle = LatLng((sw.lat + ne.lat) / 2, (sw.lng + ne.lng) / 2)
        grid = [p for p in geo.hex_bubbles(middle, ns_km, ew_km, radius)
                if geo.haversine_km(p, stop.location) > radius / 2]  # the center search already covers these
        grid.sort(key=lambda point: geo.haversine_km(point, stop.location))
        centers += grid[: config.search.max_landmark_searches_per_stop - 1]
    return [SearchArea(point, radius, [], f"stop:{stop.index}", f"{stop.name} landmarks {i}", landmarks=True)
            for i, point in enumerate(centers)]


def nearest_bubble(place: Place, bubbles: list[Bubble]) -> Optional[int]:
    if not bubbles:
        return None
    return min(bubbles, key=lambda b: geo.haversine_km(place.location, b.center)).index


def stop_bubble_budget(stop_count: int, config: RecommenderConfig, share: float = 1.0) -> int:
    """Bubbles a stop gets when a trip has `stop_count` stops: its part of `share` of search.max_place_searches
    (each bubble is a search, so a request and credits), between search.min_bubbles_per_stop and
    max_bubbles_per_stop. A trip with few stops searches each as fully as before; one with many, more lightly."""
    s = config.search
    budget = int(s.max_place_searches * share) // max(1, stop_count)
    return max(s.min_bubbles_per_stop, min(s.max_bubbles_per_stop, budget))


def within_search_budget(areas: list[SearchArea], config: RecommenderConfig) -> list[SearchArea]:
    """At most search.max_place_searches category searches (landmark searches are Wikipedia's, free, and all kept):
    the stops' own bubbles first, then what's searched along the route (meals, places to stay), thinned evenly so
    the whole road stays covered, more widely spaced."""
    cap = config.search.max_place_searches
    category = [a for a in areas if not a.landmarks]
    if len(category) <= cap:
        return areas
    stops = [a for a in category if a.segment.startswith("stop")]
    route = [a for a in category if not a.segment.startswith("stop")]
    room = max(0, cap - len(stops))
    if len(stops) > cap:  # more than the budget at the stops alone: every stop's first bubble, then each's second...
        def turn(area: SearchArea) -> int:
            number = area.label.rsplit(" ", 1)[-1]
            return int(number) if number.isdigit() else 0
        stops, room = sorted(stops, key=turn)[:cap], 0
    kept_route = [route[round(i * len(route) / room)] for i in range(room)] if room and route else []
    keep = {id(a) for a in stops + kept_route}
    dropped = len(category) - len(keep)
    logger.info("Search budget: %d of %d place searches kept (%d dropped along the route or at stops)",
                len(keep), len(category), dropped)
    return [a for a in areas if a.landmarks or id(a) in keep]


def paced_deadline(areas: list[SearchArea], deadline_s: float, config: RecommenderConfig) -> float:
    """Long enough for every category search to be sent at the paced rate and answer: deadline_s, or more for a
    trip with many (up to search.max_deadline_s)."""
    s = config.search
    count = sum(1 for a in areas if not a.landmarks)
    return min(s.max_deadline_s, max(deadline_s, count / s.geoapify_requests_per_second + 2.0))


async def run_searches(client: PlacesClient, areas: list[SearchArea], deadline_s: Optional[float] = None,
                       landmark_grace_s: float = 0.0) -> list[tuple[SearchArea, list[Place]]]:
    """Run every search concurrently; tolerate individual failures, fail only if all of them do.

    With deadline_s, searches still running when it passes are cancelled and treated as failed, so a slow
    API costs some results rather than the time budget (search.deadline_s). Landmark searches find the
    sights a trip is built around, so they get landmark_grace_s more before they're dropped."""

    async def one(area: SearchArea) -> Optional[list[Place]]:
        try:
            if area.landmarks:
                return await client.search_landmarks(area.center, area.radius_km)
            return await client.search_nearby(area.center, area.radius_km, area.included_types)
        except PlacesUnavailable:
            logger.warning("Search failed for %s", area.label)
            return None

    tasks = [asyncio.create_task(one(a)) for a in areas]
    if not tasks:
        return []
    done, pending = await asyncio.wait(tasks, timeout=deadline_s)
    landmarks = {task for task, area in zip(tasks, areas) if area.landmarks and task in pending}
    if landmarks and landmark_grace_s > 0:
        late, _ = await asyncio.wait(landmarks, timeout=landmark_grace_s)
        done, pending = done | late, pending - late
    for task in pending:
        task.cancel()
    if pending:
        logger.warning("%d of %d searches missed the %.1fs deadline and were dropped", len(pending), len(tasks),
                       deadline_s or 0)
    results = [task.result() if task in done else None for task in tasks]
    if all(r is None for r in results):
        raise PlacesUnavailable()
    return [(area, places) for area, places in zip(areas, results) if places is not None]


def serves_local_cuisine(place: Place, country_code: Optional[str], config: RecommenderConfig) -> bool:
    """Whether a place serves its country's own food (sources.local_cuisines): "tapas_restaurant" in Spain."""
    local = config.sources.local_cuisines.get((place.country_code or country_code or "").lower(), [])
    served = {t.removesuffix("_restaurant") for t in place.types if t.endswith("_restaurant")}
    return bool(served.intersection(local))


class CandidateCollector:
    """Dedupes places by id (a Wikidata id when the place has one, so the OSM and Wikipedia sightings of
    one place merge). `locate` decides where a place sits on the trip (or None to drop it). The first
    sighting decides where it sits, so add stop results before corridor results; later sightings only
    fill in what it lacks (hours, cuisine, fame).

    Local picks are meal spots serving the country's own cuisine, or famous enough for Wikipedia."""

    def __init__(self, locate: Callable[[Place], Optional[Candidate]], config: RecommenderConfig,
                 country_code: Optional[str] = None) -> None:
        self._locate = locate
        self._config = config
        self._country = country_code
        self._by_id: dict[str, Candidate] = {}

    def add(self, place: Place, landmark: bool = False) -> None:
        existing = self._by_id.get(place.id)
        if existing is not None:
            existing.place.merge(place)
            existing.landmark |= landmark
            return
        if place.business_status not in (None, "OPERATIONAL"):
            return
        # Closed by its name, found gone before, or on the blocklist (places/unsuitable.py): never planned.
        if unsuitable_candidate(place.name, place.summary, place.wikidata, self._config):
            return
        candidate = self._locate(place)
        if candidate is not None:
            candidate.landmark = landmark
            self._by_id[place.id] = candidate

    def add_must_visit(self, place: Place, locate: Optional[Callable[[Place], Optional[Candidate]]] = None) -> Optional[Candidate]:
        """Add a place the traveler must visit, flagged, even if OSM marks it closed. `locate` replaces the
        collector's own (e.g. a road trip's wider allowance off the route). None if it isn't on the trip."""
        existing = self._by_id.get(place.id)
        if existing is not None:  # search found it too: one candidate, with what both sightings know
            existing.place.merge(place)
            existing.must_visit = True
            return existing
        candidate = (locate or self._locate)(place)
        if candidate is not None:
            candidate.must_visit = True
            self._by_id[place.id] = candidate
        return candidate

    def add_all(self, batches: list[tuple[SearchArea, list[Place]]]) -> None:
        for area, places in batches:
            for place in places:
                self.add(place, landmark=area.landmarks)

    @property
    def candidates(self) -> list[Candidate]:
        meal_categories = set(self._config.meals.categories)
        found = list(self._by_id.values())
        for c in found:
            if c.category in meal_categories:
                c.local_pick = c.place.notability > 0 or serves_local_cuisine(c.place, self._country, self._config)
        return found


def stop_locator(
    stop: ResolvedStop, bubbles: list[Bubble], config: RecommenderConfig,
    bounds: Optional[tuple[LatLng, LatLng]] = None,
) -> Callable[[Place], Optional[Candidate]]:
    """Places inside the stop's area, tagged with their bubble; anything outside is dropped.

    The area is the covered rectangle (the place's own bounds plus any buffer), so a neighboring town
    that an edge bubble or a landmark search reached is left out. Without bounds, a circle of radius_km.
    `bounds` replaces the area (must-visits may sit a little past it)."""
    area = bounds or stop.area_bounds

    def locate(place: Place) -> Optional[Candidate]:
        distance = geo.haversine_km(stop.location, place.location)
        outside = (not geo.within(area, place.location) if area is not None
                   else distance > stop.radius_km)
        if outside:
            return None
        return Candidate(
            place=place, category=config.category_of(place.primary_type, place.types), segment=f"stop:{stop.index}",
            stop_index=stop.index, distance_from_center_km=round(distance, 3), area_radius_km=round(stop.radius_km, 3),
            bubble_index=nearest_bubble(place, bubbles),
        )

    return locate
