"""Must-visit places: is a specific place on this trip, and if so, where?

A must-visit is a sight, restaurant, park... the traveler wants included no matter what. It has to be
on the trip, with room that scales with the trip's size:
- destination trip: inside the destination's area (its bounds plus the surroundings the traveler will go to,
  preferences.detourKm) widened by a buffer proportional to its size (must_visit.destination_buffer), so a
  small town gets a couple of km and a big metro area much more, but nothing from Paris joins a Barcelona trip;
- road trip: inside the start, the end or a stopping spot, or within an allowance of the route that's
  proportional to the drive's length (must_visit.road_trip_off_route, never less than
  preferences.detourKm), so the Santa Monica Pier never joins a Dallas -> Durango drive.
Neither widens what the search covers: only the must-visits themselves are added, so planning costs the
same place searches with or without them (plus one place lookup per must-visit, run alongside the stops').
Towns and regions are stops, not must-visits (must_visit.settlement_tags / settlement_categories).

Used by POST /locations/must-visit/* (checks while picking) and by the search step (the final word).
"""

from __future__ import annotations

import asyncio
import time
from dataclasses import dataclass
from typing import Callable, Optional, Union

from app.errors import MustVisitIsArea, MustVisitNotFound, MustVisitOutsideTrip
from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate, LatLng, MustVisitSkip, Place, ResolvedStop
from recommendation_system.places import PlacesClient
from recommendation_system.schemas import MustVisitInput, StopInput, TripType
from recommendation_system.search.common import (
    CandidateCollector,
    mark_area,
    off_path_km,
    resolve_stop,
    road_trip_roles,
)
from recommendation_system.search.route_frame import RouteFrame

LocateFn = Callable[[Place], Optional[Candidate]]


@dataclass
class Placement:
    """Where an accepted must-visit sits on the trip."""

    segment: str  # "stop:<i>", "start", "end" or "route", like Candidate.segment
    hint: str  # "In Barcelona", "Along the route, 12 km off the road"
    off_route_km: Optional[float] = None


@dataclass
class Rejection:
    reason: str  # shown to the traveler: "1,035 km from Barcelona, outside your trip"
    is_area: bool = False  # a town or region: it should be a stop instead


@dataclass
class TripArea:
    """The parts of the world a trip covers: its stops' bounds and, on a road trip, the route."""

    trip_type: TripType
    stops: list[ResolvedStop]  # with area_bounds set
    spots: list[int]  # road trips: stopping spots between start and end
    destination: Optional[int]  # road trips: where the drive ends (None on a round trip)
    frame: Optional[RouteFrame] = None  # road trips: the route
    allowance_km: float = 0.0  # road trips: how far off the route a must-visit may be
    buffer_km: float = 0.0  # destination trips: how far past the destination's bounds a must-visit may be

    def must_visit_bounds(self, stop: ResolvedStop) -> Optional[tuple[LatLng, LatLng]]:
        """Where a must-visit may sit in this stop: its bounds, widened by the buffer on a destination trip."""
        if stop.area_bounds is None:
            return None
        return widen(stop.area_bounds, self.buffer_km) if self.buffer_km > 0 else stop.area_bounds

    def search_bounds(self) -> tuple[LatLng, LatLng]:
        """The rectangle a must-visit search is restricted to: everything the trip covers."""
        corners = [p for s in self.stops for p in (self.must_visit_bounds(s) or ())]
        if self.frame is not None:
            pad = self.allowance_km
            corners += [geo.offset_km(p, north, east) for p in self.frame.line for north, east in ((-pad, -pad), (pad, pad))]
        return (LatLng(min(p.lat for p in corners), min(p.lng for p in corners)),
                LatLng(max(p.lat for p in corners), max(p.lng for p in corners)))

    @property
    def center(self) -> LatLng:
        low, high = self.search_bounds()
        return LatLng((low.lat + high.lat) / 2, (low.lng + high.lng) / 2)

    @property
    def radius_km(self) -> float:
        return geo.haversine_km(*self.search_bounds()) / 2

    @property
    def name(self) -> str:
        if self.trip_type == "destination":
            return self.stops[0].name
        end = self.stops[self.destination] if self.destination is not None else self.stops[0]
        return f"{self.stops[0].name} → {end.name}"


def is_settlement(place: Place, config: RecommenderConfig) -> bool:
    """A town or region, as flagged by the place lookup that found it (see PlacesClient.search_places)."""
    return place.area


def widen(bounds: tuple[LatLng, LatLng], km: float) -> tuple[LatLng, LatLng]:
    low, high = bounds
    return geo.offset_km(low, -km, -km), geo.offset_km(high, km, km)


def _inside(stop: ResolvedStop, place: Place) -> bool:
    return stop.area_bounds is not None and geo.within(stop.area_bounds, place.location)


def classify(place: Place, area: TripArea, config: RecommenderConfig) -> Union[Placement, Rejection]:
    """Accept a must-visit with where it sits on the trip, or reject it with a reason for the traveler.
    Checks run in the order the road-trip search locates places: stopping spots, start, end, route."""
    if is_settlement(place, config):
        return Rejection(f"{place.name} is a town or region. Add it as a stop instead.", is_area=True)

    if area.trip_type == "destination":
        # The main destination and any extra destinations: a place in any of them is on the trip.
        for at in area.stops:
            if _inside(at, place):
                return Placement(f"stop:{at.index}", f"In {at.name}")
        stop = min(area.stops, key=lambda at: geo.haversine_km(at.location, place.location))
        km = geo.haversine_km(stop.location, place.location)
        bounds = area.must_visit_bounds(stop)
        if bounds is not None and geo.within(bounds, place.location):
            return Placement(f"stop:{stop.index}", f"Just outside {stop.name}, {km:.0f} km from the center")
        return Rejection(f"{km:,.0f} km from {stop.name}, outside your trip")

    for i in area.spots:
        if _inside(area.stops[i], place):
            return Placement(f"stop:{i}", f"In {area.stops[i].name}")
    if _inside(area.stops[0], place):
        return Placement("start", f"In {area.stops[0].name}, where the trip starts")
    if area.destination is not None and _inside(area.stops[area.destination], place):
        name = area.stops[area.destination].name
        return Placement("end", f"In {name}, where the trip ends")
    assert area.frame is not None
    off, _ = area.frame.locate(place.location)
    if off <= area.allowance_km:
        hint = "Right on the route" if off < 1 else f"Along the route, {off:.0f} km off the road"
        return Placement("route", hint, off_route_km=off)
    return Rejection(f"{off:,.0f} km from your route, outside your trip")


def buffer_km(stop: ResolvedStop, config: RecommenderConfig) -> float:
    """How far past a destination's bounds a must-visit may be: a share of the destination's radius."""
    return config.must_visit.destination_buffer.of(stop.radius_km)


def route_km(frame: RouteFrame) -> float:
    """The drive's length in road km."""
    return frame.cum[-1] * frame.road_per_line_km if frame.cum else 0.0


def allowance_km(drive_km: float, detour_km: Optional[float], config: RecommenderConfig) -> float:
    """How far off a road trip's route a must-visit may be: a share of the drive's length, and never less
    than how far off it suggestions may be."""
    return max(off_path_km("road_trip", detour_km, config), config.must_visit.road_trip_off_route.of(drive_km))


def trip_area_from(
    trip_type: TripType, stops: list[ResolvedStop], round_trip: bool, frame: Optional[RouteFrame],
    detour_km: Optional[float], config: RecommenderConfig,
) -> TripArea:
    """A TripArea from stops whose area_bounds are already set (and the route, on a road trip)."""
    if trip_type == "destination":
        return TripArea(trip_type, stops, [], None, buffer_km=buffer_km(stops[0], config))
    assert frame is not None
    _, spots, destination = road_trip_roles(len(stops), round_trip)
    return TripArea(trip_type, stops, spots, destination, frame, allowance_km(route_km(frame), detour_km, config))


_CACHE_TTL_S = 30 * 60
_CACHE_SIZE = 64
_cache: dict[tuple[object, ...], tuple[float, TripArea]] = {}


async def build_trip_area(
    trip_type: TripType, stops: list[StopInput], round_trip: bool, detour_km: Optional[float],
    client: PlacesClient, config: RecommenderConfig, use_cache: bool = True,
) -> TripArea:
    """Resolve the stops (and the fastest route, on a road trip) the way the search does.

    Picking must-visits runs several searches against the same trip, so the result is cached for a while
    (keyed by everything that shapes it) instead of reloading the stops and the route every time."""
    key = (trip_type, tuple(s.place_id for s in stops), round_trip, detour_km, config.version)
    cached = _cache.get(key) if use_cache else None
    if cached is not None and time.monotonic() - cached[0] < _CACHE_TTL_S:
        return cached[1]

    resolved = list(await asyncio.gather(*(resolve_stop(client, s, i, config) for i, s in enumerate(stops))))
    if trip_type == "road_trip" and len(resolved) == 1:
        # A round trip with only its start named: its destination is chosen when it is planned, so for now the
        # places it can include are the start's own area.
        mark_area(resolved[0], config, 0.0)
        return TripArea("destination", resolved, [], None, buffer_km=buffer_km(resolved[0], config))
    # A destination's area includes the surroundings the traveler will go to, as in destination search.
    surroundings = off_path_km(trip_type, detour_km, config) if trip_type == "destination" else 0.0
    for stop in resolved:
        mark_area(stop, config, surroundings)
    frame = None
    if trip_type == "road_trip":
        order, _, _ = road_trip_roles(len(resolved), round_trip)
        route = await client.compute_route([resolved[i].location for i in order])
        frame = RouteFrame.build(route, config.road_trip.route_resolution_km)
    area = trip_area_from(trip_type, resolved, round_trip, frame, detour_km, config)

    if use_cache:
        if len(_cache) >= _CACHE_SIZE:
            _cache.pop(min(_cache, key=lambda k: _cache[k][0]))
        _cache[key] = (time.monotonic(), area)
    return area


async def load_must_visits_leniently(
    must_visit: list[MustVisitInput], client: PlacesClient, config: RecommenderConfig, warnings: list[str],
) -> tuple[list[tuple[MustVisitInput, Place]], list[MustVisitSkip]]:
    """Load each must-visit by ID. One that can't be used (not found, or a town or region) is returned as a skip
    instead of failing the others; any other failure (the places service being down) still raises."""
    places = await asyncio.gather(*(client.place_details(m.place_id) for m in must_visit))
    loaded: list[tuple[MustVisitInput, Place]] = []
    skipped: list[MustVisitSkip] = []
    for wanted, place in zip(must_visit, places):
        if place is None:
            skipped.append(MustVisitSkip(
                wanted.place_id, wanted.name, "not_found",
                f"We couldn't find {wanted.name}. Remove it from your must-visit places and pick it again."))
        elif is_settlement(place, config):
            skipped.append(MustVisitSkip(
                wanted.place_id, wanted.name, "is_area",
                f"{place.name} is a town or region. Add it as a stop instead of a must-visit place."))
        else:
            if place.business_status not in (None, "OPERATIONAL"):
                warnings.append(f"{place.name} is marked as closed on OpenStreetMap. It's kept on your plan because "
                                "it's a must-visit; check before you go.")
            loaded.append((wanted, place))
    return loaded, skipped


_SKIP_ERRORS: dict[str, type[Exception]] = {
    "not_found": MustVisitNotFound, "is_area": MustVisitIsArea, "outside_trip": MustVisitOutsideTrip}


async def load_must_visits(
    must_visit: list[MustVisitInput], client: PlacesClient, config: RecommenderConfig, warnings: list[str],
) -> list[Place]:
    """Load each must-visit by ID, for checking one as it is picked (the add routes): raises MustVisitNotFound
    or MustVisitIsArea naming the first that can't be used. Planning uses load_must_visits_leniently."""
    loaded, skipped = await load_must_visits_leniently(must_visit, client, config, warnings)
    if skipped:
        raise _SKIP_ERRORS[skipped[0].code](skipped[0].message)
    return [place for _, place in loaded]


def split_on_trip(
    pairs: list[tuple[MustVisitInput, Place]], area: TripArea, config: RecommenderConfig,
) -> tuple[list[tuple[MustVisitInput, Place]], list[MustVisitSkip]]:
    """The must-visits that are on the trip, and a skip for each that isn't."""
    kept: list[tuple[MustVisitInput, Place]] = []
    skipped: list[MustVisitSkip] = []
    for wanted, place in pairs:
        verdict = classify(place, area, config)
        if isinstance(verdict, Rejection):
            skipped.append(MustVisitSkip(wanted.place_id, wanted.name, "outside_trip",
                                         f"{place.name} isn't on this trip: {verdict.reason}."))
        else:
            kept.append((wanted, place))
    return kept, skipped


def fits_route(places: list[Place], area: TripArea, config: RecommenderConfig) -> bool:
    """Whether every must-visit is on the trip with this area's route (used to vet a scenic route)."""
    return all(isinstance(classify(p, area, config), Placement) for p in places)


def check_on_trip(places: list[Place], area: TripArea, config: RecommenderConfig) -> None:
    """Raise MustVisitOutsideTrip, naming the place and why, for the first must-visit that isn't on the trip."""
    for place in places:
        verdict = classify(place, area, config)
        if isinstance(verdict, Rejection):
            raise MustVisitOutsideTrip(f"{place.name} isn't on this trip: {verdict.reason}.")


def add_must_visits(
    collector: CandidateCollector, pairs: list[tuple[MustVisitInput, Place]], locate: LocateFn,
    planned_ids: dict[str, str],
) -> list[MustVisitSkip]:
    """Make sure the pool has every must-visit (already checked with split_on_trip), flagged. `locate` is the
    search's own locator (on road trips with the must-visit allowance for the route), so a must-visit gets the same
    segment, bubble and distances as if search had found it. The locator and classify only disagree at an area's
    very edge: that must-visit is returned as a skip. `planned_ids` gets, for each one added, the id it was picked by
    -> the id of the candidate planned for it."""
    skipped: list[MustVisitSkip] = []
    for wanted, place in pairs:
        candidate = collector.add_must_visit(place, locate)
        if candidate is not None:
            planned_ids[wanted.place_id] = candidate.place.id
        else:
            skipped.append(MustVisitSkip(wanted.place_id, wanted.name, "outside_trip",
                                         f"{place.name} isn't on this trip: it's outside the area it covers."))
    return skipped
