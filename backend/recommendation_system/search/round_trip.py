"""A round trip's way home: a trip of its own, not the way out again.

1. The traveler's own locations (the start and the places they added) are ordered into the shortest loop by the
   distances between every pair. A loop is circular when its way back bows away from the way out
   (`closing_separation`); then the trip goes round and nothing else is needed.
2. Otherwise (one place added, or places that lie out and back along one line) the way home is routed through an
   anchor: a city, national park or other place worth a trip of its own, found with one wide query between the
   turning point and home (`choose_anchor`), off the road driven out so the road home is a different one: the anchor
   is checked against the route out itself, and the way home through it is routed and turned down if it mostly
   retraces the way out (`return_overlap`).
3. When no such place exists, the way home is the same road, and the places along it are shared out between the way
   out and the way back so each gets different ones (`share_overlapping_roads`).
"""

from __future__ import annotations

import asyncio
import itertools
import logging
import math
from dataclasses import dataclass, field
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Candidate, LatLng, Place, ResolvedStop
from recommendation_system.places import PlacesClient
from recommendation_system.places.destination_rules import near_a_sight
from recommendation_system.search.exclusions import PlacesToAvoid
from recommendation_system.search.route_frame import RouteFrame

logger = logging.getLogger(__name__)


@dataclass
class RoundTripPlan:
    # "loop": the traveler's places form a circle; "anchor": home via a place added; "same_road": no anchor fits, home
    # by the same road (or a similar one); "same_route": a region with no stored list, home by exactly the same route;
    # "as_listed": the same, with several places, kept in the order given
    mode: str
    order: list[int]  # stop indices in driving order, start first and last
    spots: list[int]  # the stops the trip stays at (everything but the start)
    stops: list[ResolvedStop]  # the traveler's stops, then any anchor added
    notes: list[str] = field(default_factory=list)


def tour_km(points: list[LatLng], order: list[int]) -> float:
    """Length of the closed tour start -> order... -> start (order lists indices into points, 1..n-1)."""
    path = [0, *order, 0]
    return sum(geo.haversine_km(points[a], points[b]) for a, b in zip(path, path[1:]))


def best_tour(points: list[LatLng], max_exact: int) -> list[int]:
    """The visiting order of points[1:] that makes the shortest closed tour from points[0]: every order for up to
    max_exact places, else nearest-neighbor improved by 2-opt."""
    others = list(range(1, len(points)))
    if len(others) <= max_exact:
        return list(min(itertools.permutations(others), key=lambda o: tour_km(points, list(o))))
    order, left, here = [], set(others), 0
    while left:
        here = min(left, key=lambda i: geo.haversine_km(points[here], points[i]))
        order.append(here)
        left.discard(here)
    improved = True
    while improved:
        improved = False
        for i in range(len(order) - 1):
            for j in range(i + 1, len(order)):
                trial = order[:i] + order[i:j + 1][::-1] + order[j + 1:]
                if tour_km(points, trial) + 1e-9 < tour_km(points, order):
                    order, improved = trial, True
    return order


def closing_separation(path: list[LatLng]) -> float:
    """How far the last leg home bows away from the way out, as a share of that leg: 0 when it is the same road,
    larger the more the loop opens up. `path` is the start, then the places in order; the closing leg runs from
    the last place back to the start and is compared with every leg before it (with a single place, the way out
    is the only leg). Sampled at nine points along the closing leg."""
    if len(path) < 2:
        return 0.0
    closing = geo.haversine_km(path[-1], path[0])
    if closing <= 0:
        return 0.0
    line = path[:-1] if len(path) > 2 else [path[0], path[-1]]
    if len(line) < 2:
        return 0.0
    cum = geo.cumulative_km(line)
    total = 0.0
    for k in range(1, 10):
        f = k / 10
        point = LatLng(path[-1].lat + (path[0].lat - path[-1].lat) * f, path[-1].lng + (path[0].lng - path[-1].lng) * f)
        off, _ = geo.project_onto_route(point, line, cum)
        total += off
    return (total / 9) / closing


def cross_and_along(point: LatLng, a: LatLng, b: LatLng) -> tuple[float, float]:
    """(km off the straight line a-b, how far along it as a share of its length) for `point`."""
    length = geo.haversine_km(a, b)
    off, along = geo.project_onto_route(point, [a, b], [0.0, length])
    return off, (along / length if length > 0 else 0.0)


SIGHTS = ("national_park", "tourist_attraction")


def draws_people(place: Place, pool: list[Place], config: RecommenderConfig) -> tuple[bool, bool]:
    """(whether the place is worth routing home through for what there is to do there, whether a sight is why).
    Parks and attractions always are. A big city is. A smaller city only with something to see: a historic center,
    a national park or famous sight close by, or fame of its own."""
    cfg = config.road_trip.round_trip
    if place.tier is not None:  # rated when the stored list was built (places/destination_rules.py)
        return True, near_a_sight(place)
    if place.primary_type in SIGHTS:
        return True, False
    if (place.population or 0) >= cfg.large_city_population:
        return True, False
    near = any(o is not place and o.primary_type in SIGHTS
               and geo.haversine_km(o.location, place.location) <= cfg.sight_near_km for o in pool)
    text = (place.summary or "").lower()
    historic = any(w in text for w in cfg.historic_words)
    return near or historic or place.notability >= cfg.interesting_city_notability, near


def famous_enough(place: Place, config: RecommenderConfig) -> bool:
    """Whether the place clears the fame bar for a trip of its own. A rated place (from the stored list) cleared the
    list's own bars when it was built; a place from the live search needs min_notability (min_sight_notability for
    a park or sight)."""
    if place.tier is not None:
        return True
    cfg = config.road_trip.round_trip
    return place.notability >= (cfg.min_sight_notability if place.primary_type in SIGHTS else cfg.min_notability)


def fame_points(place: Place) -> float:
    """What a place's standing counts for in a ranking: its rating when it has one (0-100 -> 0-5, about what log1p
    gives the 150 editions of a well-known city), else log1p of its editions."""
    return place.worth_score / 20 if place.worth_score is not None else math.log1p(place.notability)


def viable_anchors(
    candidates: list[Place], turn: LatLng, home: LatLng, avoid: list[LatLng], config: RecommenderConfig,
    outbound: Optional[list[LatLng]] = None,
) -> list[tuple[float, Place]]:
    """The candidates that make a distinct way home from `turn` to `home`, best first with their score: worth a trip
    of their own (fame, and for a city, something to do there), between the two ends, off the straight line, not much
    longer than going straight, and heading home: no further from `home` than `turn` is, by more than
    max_farther_than_destination. With `outbound` (the road driven out), also as far off that road as off the line:
    a road out that bows to one side would otherwise make an anchor on that side the same way home."""
    cfg = config.road_trip.round_trip
    direct = geo.haversine_km(turn, home)
    out_cum = geo.cumulative_km(outbound) if outbound else None
    scored: list[tuple[float, Place]] = []
    for place in candidates:
        if not famous_enough(place, config) or any(geo.haversine_km(place.location, a) < 25 for a in avoid):
            continue
        worth, near_sight = draws_people(place, candidates, config)
        if not worth:
            continue
        ratio = (geo.haversine_km(turn, place.location) + geo.haversine_km(place.location, home)) / direct
        off, along = cross_and_along(place.location, turn, home)
        if geo.haversine_km(place.location, home) > (1 + cfg.max_farther_than_destination) * direct:
            continue  # the way home goes home: no further from the start than the destination, give or take 10%
        if (ratio > cfg.max_return_ratio or off < max(cfg.min_offset_km, cfg.min_offset_ratio * direct)
                or not cfg.min_along_ratio <= along <= 1 - cfg.min_along_ratio):
            continue
        if outbound and out_cum is not None:
            off_road, _ = geo.project_onto_route(place.location, outbound, out_cum)
            if off_road < max(cfg.min_offset_km, cfg.min_offset_ratio * direct):
                continue  # on (or by) the road out: going home through it is going home the same way
        bonus = {"national_park": 0.6, "city": 0.3}.get(place.primary_type or "", 0.0)
        bonus += 0.4 * near_sight + 0.3 * ((place.population or 0) >= cfg.large_city_population)
        scored.append((fame_points(place) + bonus - 2.5 * (ratio - 1), place))
    return sorted(scored, key=lambda s: -s[0])


def return_overlap(way_home: list[LatLng], outbound: list[LatLng], within_km: float) -> float:
    """The share of the way home (by length) that runs within `within_km` of the road out."""
    home_pts = geo.thin(way_home, 5.0)
    out_pts = geo.thin(outbound, 5.0)
    if len(home_pts) < 2 or len(out_pts) < 2:
        return 0.0
    out_cum = geo.cumulative_km(out_pts)
    shared = total = 0.0
    for a, b in zip(home_pts, home_pts[1:]):
        seg = geo.haversine_km(a, b)
        mid = LatLng((a.lat + b.lat) / 2, (a.lng + b.lng) / 2)
        total += seg
        if geo.project_onto_route(mid, out_pts, out_cum)[0] <= within_km:
            shared += seg
    return shared / total if total > 0 else 0.0


def sideways_centers(turn: LatLng, home: LatLng, direct: float) -> list[tuple[LatLng, float]]:
    """Two search circles, one either side of the road home, centered where a distinct way home would lie (the middle
    of the way, off the line by about a quarter of its length). Smaller than one circle across the road, so cheaper
    to search where the area is dense."""
    mid = LatLng((turn.lat + home.lat) / 2, (turn.lng + home.lng) / 2)
    north = (home.lat - turn.lat) * 111.2
    east = (home.lng - turn.lng) * 111.2 * math.cos(math.radians(mid.lat))
    length = math.hypot(north, east) or 1.0
    side = min(350.0, max(80.0, 0.28 * direct))
    radius = min(250.0, max(80.0, 0.3 * direct))
    return [(geo.offset_km(mid, sign * side * east / length, sign * side * -north / length), radius)
            for sign in (1, -1)]


async def choose_anchor(
    turn: ResolvedStop, home: ResolvedStop, avoid: list[LatLng], client: PlacesClient, config: RecommenderConfig,
    outbound: Optional[list[LatLng]] = None, excluded: Optional[PlacesToAvoid] = None,
) -> Optional[Place]:
    """The best place to route home through. One wide query centered between the turning point and home; when that
    finds nothing that makes a distinct way home (or can't be answered), a query on each side of the road. With
    `outbound` (the road out), the best few are routed and the first whose way home doesn't retrace it is taken."""
    cfg = config.road_trip.round_trip
    direct = geo.haversine_km(turn.location, home.location)
    if direct < 10:
        return None
    mid = LatLng((turn.location.lat + home.location.lat) / 2, (turn.location.lng + home.location.lng) / 2)
    wide = min(cfg.max_search_radius_km, max(cfg.min_search_radius_km, cfg.search_radius_ratio * direct))

    async def ask(center: LatLng, radius: float) -> list[Place]:
        try:
            found = await client.search_destinations(center, radius)
        except Exception as exc:  # the way home is the same road, with its own stops
            logger.warning("Return anchor search failed: %r", exc)
            return []
        return await excluded.keep(found) if excluded is not None else found  # never through an excluded place

    ranked = viable_anchors(await ask(mid, wide), turn.location, home.location, avoid, config, outbound)
    if not ranked:
        sides = await asyncio.gather(*(ask(c, r) for c, r in sideways_centers(turn.location, home.location, direct)))
        ranked = viable_anchors([p for found in sides for p in found], turn.location, home.location, avoid, config,
                                outbound)
    if not ranked:
        return None
    if not outbound:
        return ranked[0][1]
    for _, place in ranked[: cfg.anchor_route_checks]:
        try:
            way_home = await client.compute_route([turn.location, place.location, home.location])
        except Exception as exc:  # can't route through it: try the next
            logger.warning("Could not route home through %s: %r", place.name, exc)
            continue
        shared = return_overlap(way_home.polyline, outbound, cfg.overlap_km)
        if shared <= cfg.max_return_overlap:
            return place
        logger.info("Return anchor %s skipped: %.0f%% of the way home retraces the way out", place.name, shared * 100)
    return None


def anchor_stop(place: Place, home: ResolvedStop, index: int, config: RecommenderConfig) -> ResolvedStop:
    from recommendation_system.search.common import mark_area

    stop = ResolvedStop(
        index=index, query=place.name, name=place.name, place_id=place.id, location=place.location,
        radius_km=config.search.default_span_km / 2.0, country_code=home.country_code,
    )
    mark_area(stop, config)
    return stop


async def choose_trip_destination(
    origin: ResolvedStop, day_count: int, max_drive_hours: float, client: PlacesClient, config: RecommenderConfig,
    excluded: Optional[PlacesToAvoid] = None,
) -> Optional[Place]:
    """Where a round trip with no destination added goes: a city, national park or attraction worth the trip, out as
    far as the days and the daily drive allow (the days left after a stay at the destination and one at the way home's
    anchor, driven out and back by two different roads), and nearer the far end of that than the near. None when the
    trip is too short for any, or there is no list of places to choose from here."""
    cfg = config.road_trip.round_trip
    if not cfg.search_outside_stored_regions and not await client.stored_destinations_cover(origin.location):
        return None
    road_km = max(1, day_count - 3) * max_drive_hours * cfg.road_speed_kmh
    reach = min(cfg.max_destination_reach_km, road_km / 2.75)  # out + back by another road is ~2.2 x the line, +25% for bends
    if reach < cfg.min_destination_reach_km:
        return None
    try:
        found = await client.search_destinations(origin.location, reach)
    except Exception as exc:
        logger.warning("Destination search failed: %r", exc)
        return None
    if excluded is not None:
        found = await excluded.keep(found)
    scored: list[tuple[float, Place]] = []
    for place in found:
        distance = geo.haversine_km(origin.location, place.location)
        if not famous_enough(place, config) or distance < max(100.0, 0.35 * reach) or distance > reach:
            continue
        worth, near_sight = draws_people(place, found, config)
        if not worth:
            continue
        bonus = {"national_park": 0.6, "city": 0.3}.get(place.primary_type or "", 0.0)
        bonus += 0.4 * near_sight + 0.3 * ((place.population or 0) >= cfg.large_city_population)
        scored.append((fame_points(place) + bonus - 1.5 * abs(distance / reach - 0.75), place))
    return max(scored, key=lambda s: s[0])[1] if scored else None


async def plan_round_trip(
    stops: list[ResolvedStop], client: PlacesClient, config: RecommenderConfig,
    excluded: Optional[PlacesToAvoid] = None,
) -> RoundTripPlan:
    """Order the traveler's stops into a loop when one exists, else find a distinct way home through an anchor, else
    keep the same road (see the module docstring). `stops` are the traveler's, start first; the plan's `stops`
    are those, unchanged in place, plus any anchor appended."""
    cfg = config.road_trip.round_trip
    n = len(stops)
    points = [s.location for s in stops]
    user_order = list(range(1, n))
    notes: list[str] = []

    if not cfg.search_outside_stored_regions and not await client.stored_destinations_cover(*points):
        # No stored list of places here, and a live search is switched off: home is the way we came, the traveler's
        # places in the order given, with different stops on the way back.
        notes.append("There's no list of places worth a trip around here yet, so the way home is the same route, with "
                     "different stops on the way back.")
        return RoundTripPlan("same_route" if n == 2 else "as_listed", [0, *user_order, 0], list(user_order),
                             list(stops), notes)

    order = user_order
    if n >= 3:
        best = best_tour(points, cfg.max_loop_stops)
        if tour_km(points, user_order) > cfg.keep_user_order_within * tour_km(points, best):
            order = best
        if closing_separation([points[0], *(points[i] for i in order)]) >= cfg.loop_min_separation:
            return RoundTripPlan("loop", [0, *order, 0], list(order), list(stops), notes)

    turn = stops[order[-1]]
    avoid = [s.location for s in stops]
    # The road actually driven out, so the way home can be kept off it (the straight line alone misses a road that
    # bows to one side). Without it, the anchor is judged against the straight line only.
    outbound: Optional[list[LatLng]] = None
    try:
        outbound = (await client.compute_route([stops[0].location, *(stops[i].location for i in order)])).polyline
    except Exception as exc:
        logger.warning("Could not route the way out to check the way home against it: %r", exc)
    place = await choose_anchor(turn, stops[0], avoid, client, config, outbound, excluded)
    if place is not None:
        anchor = anchor_stop(place, stops[0], n, config)
        return RoundTripPlan("anchor", [0, *order, n, 0], [*order, n], [*stops, anchor], notes)
    notes.append("No city, national park or landmark worth a trip of its own lies off the road home, so the way back "
                 "follows the same road with different stops than the way out.")
    return RoundTripPlan("same_road", [0, *order, 0], list(order), list(stops), notes)


def share_overlapping_roads(
    candidates: list[Candidate], frame: "RouteFrame", width_km: float, min_gap_km: float,
) -> int:
    """Places along a stretch of road the trip drives twice (the way home retraces the way out, or shares a highway
    into town) are found beside the road once: the nearest stretch wins, so the other pass would get none. Share
    those places between the passes, most notable first, alternately, so the way back has stops of its own. A place by
    one stretch only stays where it is. Returns how many places moved to their later pass."""
    moved = 0
    twice: list[tuple[Candidate, list[tuple[float, float]]]] = []
    for c in candidates:
        if c.segment != "route" or c.must_visit:
            continue
        passes = frame.occurrences(c.place.location, width_km, min_gap_km)
        if len(passes) > 1:
            twice.append((c, passes))
    twice.sort(key=lambda item: (-item[0].place.notability, item[0].place.name))
    for rank, (c, passes) in enumerate(twice):
        off, along = passes[0] if rank % 2 == 0 else passes[-1]
        moved += rank % 2
        c.along_route_km = round(along, 2)
        c.detour_km = round(off, 3)
        c.leg_index = frame.leg_of(along)
    return moved
