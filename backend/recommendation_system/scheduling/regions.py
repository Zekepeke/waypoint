"""Splits a stay into one section per day, each built around its pillar.

1. Sections: the bubbles that have places are grouped into exactly one section per day, balanced by
   how much there is to do (not by bubble count), so a rich center splits into several small sections
   and quiet outskirts stay one large one. A bubble holding more than a day's worth of the trip's
   highlights (its top days * per_day places; schedule.split_bubble_highlight_days) is broken into its
   individual places first, so a dense center like an old town and the district next to it can become
   separate sections. With fewer bubbles than days, places are grouped instead.
2. Pillar: the best place in each section. It's the main event that section's day is structured around.
3. Day: the pillar's bubble plus the nearest bubbles of its section (about
   schedule.bubbles_per_day_zone, with enough places to choose from) give the day's picks: the pillar
   and the best places around it. The rest of the section, nearest the pillar first, is the day's
   backup pool.
4. Must-visits are pinned: each joins the picks of the day whose section holds it (or the nearest
   day), replacing that day's weakest pick if it's full, and spilling to the next-nearest day when one
   day already has a full day of must-visits. Nothing ever swaps a must-visit out.
5. A top place no day picked (its section had more highlights than one day holds) replaces the
   weakest pick (never the pillar or a must-visit) of the nearest day whose section reaches it.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import Optional, Union

from recommendation_system import geo
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, LatLng, ScoredCandidate
from recommendation_system.scoring import select_top


@dataclass
class DayZone:
    """One day's section of the stop and the pillar it's built around."""

    center: Optional[LatLng] = None  # None for a day with nothing left to plan (more days than places)
    reach_km: float = 0.0  # from the section's center to the farthest edge of its bubbles
    pillar: Optional[ScoredCandidate] = None  # the section's best place: the day is built around it
    places: list[ScoredCandidate] = field(default_factory=list)  # the section's places, nearest the pillar first
    picks: list[ScoredCandidate] = field(default_factory=list)  # what the day starts with, pillar first
    bubbles: list[int] = field(default_factory=list)  # search bubbles the section covers (all or part of)

    def reaches(self, location: LatLng, slack_km: float) -> bool:
        """Whether a place is close enough to join this day: inside the section or just past its edge.
        A day with no section takes anything."""
        return self.center is None or geo.haversine_km(location, self.center) <= self.reach_km + slack_km


@dataclass
class _Cell:
    center: LatLng
    radius_km: float
    places: list[ScoredCandidate] = field(default_factory=list)
    bubble_index: Optional[int] = None


def _bubble_cells(activities: list[ScoredCandidate], bubbles: list[Bubble]) -> list[_Cell]:
    """One cell per bubble with places in it; places without a known bubble are cells of their own."""
    by_index = {b.index: b for b in bubbles}
    cells: dict[Union[int, str], _Cell] = {}
    for sc in sorted(activities, key=lambda s: s.rank):
        bubble = by_index.get(sc.candidate.bubble_index) if sc.candidate.bubble_index is not None else None
        if bubble is not None:
            cell = cells.setdefault(bubble.index, _Cell(bubble.center, bubble.radius_km, bubble_index=bubble.index))
        else:
            cell = cells.setdefault(sc.place.id, _Cell(sc.place.location, 0.0, bubble_index=sc.candidate.bubble_index))
        cell.places.append(sc)
    return list(cells.values())


def _place_cells(activities: list[ScoredCandidate]) -> list[_Cell]:
    return [_Cell(sc.place.location, 0.0, [sc], sc.candidate.bubble_index)
            for sc in sorted(activities, key=lambda s: s.rank)]


def _split_rich_cells(cells: list[_Cell], days: int, per_day: int, highlight_days: float) -> list[_Cell]:
    """Breaks any bubble holding more than a day's worth of highlights into its places, so sections can
    divide it (an old town and the next district over, inside one big bubble).

    Highlights are the trip's top days * per_day places, what it would schedule if nothing got in the
    way; a day's worth is highlight_days * per_day of them.
    """
    if days <= 1:
        return cells
    ranked = sorted((sc for c in cells for sc in c.places), key=lambda sc: sc.rank)
    highlights = {id(sc) for sc in ranked[: days * per_day]}
    limit = highlight_days * per_day
    result: list[_Cell] = []
    for cell in cells:
        rich = sum(id(sc) in highlights for sc in cell.places) > limit
        result += _place_cells(cell.places) if rich and len(cell.places) > 1 else [cell]
    return result


def _worth(cell: _Cell, threshold: float) -> float:
    """How much a cell has to do: each place counts by how far it scores above the threshold, so a
    bubble of highlights outweighs a bubble of filler."""
    return sum(max(0.0, sc.score - threshold) for sc in cell.places) + 0.01 * len(cell.places)


def _worth_cutoff(activities: list[ScoredCandidate], days: int, per_day: int, config: RecommenderConfig) -> float:
    """The score a place must beat to count toward a section's worth: the scoring threshold, or the score of
    the trip's (2 * days * per_day)th best place if higher. A day is earned by places that could make the
    trip, not by an outskirt full of filler (a big city has hundreds of places just above the threshold)."""
    ranked = sorted((sc.score for sc in activities), reverse=True)
    depth = 2 * days * per_day
    return max(config.scoring.threshold, ranked[depth - 1] if len(ranked) >= depth else 0.0)


def _sections(cells: list[_Cell], days: int, threshold: float) -> list[list[_Cell]]:
    """Exactly min(days, len(cells)) groups of neighboring cells, balanced by worth.

    Only cells with a place above the threshold shape the groups (when there are enough of them): an outskirt
    of filler joins the nearest group as backup instead of becoming a day of its own."""
    worthy = [c for c in cells if any(sc.score > threshold for sc in c.places)]
    shaping = worthy if len(worthy) >= days else cells
    labels = geo.value_balanced_clusters([c.center for c in shaping], [_worth(c, threshold) for c in shaping], days)
    groups: dict[int, list[_Cell]] = {}
    for cell, label in zip(shaping, labels):
        groups.setdefault(label, []).append(cell)
    sections = list(groups.values())
    for cell in cells:
        if not any(cell is c for c in shaping):
            nearest = min(sections, key=lambda g: min(geo.haversine_km(cell.center, c.center) for c in g))
            nearest.append(cell)
    return sections


def _day(section: list[_Cell], min_cells: float, per_day: int, config: RecommenderConfig) -> DayZone:
    """The section's day: its pillar, the bubbles around it, and the best places there."""
    places = [sc for c in section for sc in c.places]
    pillar = min(places, key=lambda sc: sc.rank)
    home = next(c for c in section if pillar in c.places)

    # The day's core: the pillar's bubble, then its nearest neighbors in the section, until it has
    # about min_cells bubbles and enough places to choose from.
    core = [home]
    for cell in sorted((c for c in section if c is not home), key=lambda c: geo.haversine_km(home.center, c.center)):
        if len(core) >= min_cells and sum(len(c.places) for c in core) >= 2 * per_day:
            break
        core.append(cell)
    core_places = sorted((sc for c in core for sc in c.places if sc is not pillar), key=lambda sc: sc.rank)

    center = LatLng(sum(c.center.lat for c in section) / len(section), sum(c.center.lng for c in section) / len(section))
    reach = max(geo.haversine_km(center, c.center) + c.radius_km for c in section)
    in_core = {id(sc) for sc in core_places}
    rest = sorted((sc for sc in places if sc is not pillar and id(sc) not in in_core),
                  key=lambda sc: geo.haversine_km(pillar.place.location, sc.place.location))
    bubbles = sorted({c.bubble_index for c in section if c.bubble_index is not None})
    return DayZone(center=center, reach_km=reach, pillar=pillar, places=[pillar] + core_places + rest,
                   picks=[pillar] + select_top(core_places, per_day - 1, 1, config), bubbles=bubbles)


def _rescue(zones: list[DayZone], activities: list[ScoredCandidate], days: int, per_day: int, slack_km: float) -> None:
    """Top places that no day picked replace the weakest pick (never the pillar) of the nearest day
    whose section reaches them."""
    picked = {id(sc) for z in zones for sc in z.picks}
    top = sorted(activities, key=lambda sc: sc.rank)[: days * per_day]
    for sc in top:
        if id(sc) in picked:
            continue
        distance = {id(z): geo.haversine_km(sc.place.location, z.center) for z in zones if z.center is not None}
        reachable = sorted((z for z in zones if id(z) in distance and z.reaches(sc.place.location, slack_km)),
                           key=lambda z: distance[id(z)])
        # Nearest first; its own section is usually nearest but already full of better places.
        for zone in reachable:
            if len(zone.picks) < per_day:
                zone.picks.append(sc)
            else:
                swappable = [p for p in zone.picks if p is not zone.pillar and not p.candidate.must_visit]
                weakest = min(swappable, key=lambda p: (p.score, -p.rank), default=None)
                if weakest is None or sc.score <= weakest.score:
                    continue
                zone.picks[zone.picks.index(weakest)] = sc
                picked.discard(id(weakest))
            picked.add(id(sc))
            break


def _pin_must_visits(zones: list[DayZone], activities: list[ScoredCandidate], per_day: int) -> None:
    """Every must-visit ends up in some day's picks: its own section's day if that day has room for
    another must-visit, else the nearest day that does (or, with must-visits everywhere, its own day)."""
    active = [z for z in zones if z.center is not None]
    picked = {id(sc) for z in zones for sc in z.picks}
    for sc in sorted((a for a in activities if a.candidate.must_visit), key=lambda a: a.rank):
        if id(sc) in picked or not active:
            continue
        here = sc.place.location
        home = next((z for z in active if any(p is sc for p in z.places)), None)
        by_distance = sorted(active, key=lambda z: (z is not home, geo.haversine_km(here, z.center)))  # type: ignore[arg-type]
        zone = next((z for z in by_distance if sum(p.candidate.must_visit for p in z.picks) < per_day), by_distance[0])
        if len(zone.picks) >= per_day:
            swappable = [p for p in zone.picks if p is not zone.pillar and not p.candidate.must_visit]
            if swappable:
                zone.picks.remove(min(swappable, key=lambda p: (p.score, -p.rank)))
        zone.picks.append(sc)
        picked.add(id(sc))


def zone_slack_km(bubbles: list[Bubble]) -> float:
    """How far past a section's edge a day may reach: one bubble. Without bubbles (an old stored search)
    there's no meaningful size, so reach isn't limited."""
    return max((b.radius_km for b in bubbles), default=math.inf)


def plan_day_zones(
    activities: list[ScoredCandidate], bubbles: list[Bubble], days: int, per_day: int, config: RecommenderConfig
) -> list[DayZone]:
    """Exactly `days` sections, best pillar first; each with its pillar and up to per_day picks."""
    days = max(1, days)
    threshold = _worth_cutoff(activities, days, per_day, config)
    cells = _bubble_cells(activities, bubbles)
    if len(cells) < days:  # too few bubbles for a section per day: group places instead
        cells = _place_cells(activities)
    cells = _split_rich_cells(cells, days, per_day, config.schedule.split_bubble_highlight_days)
    if not cells:
        return [DayZone() for _ in range(days)]

    zones = [_day(section, config.schedule.bubbles_per_day_zone, per_day, config)
             for section in _sections(cells, days, threshold)]
    zones.sort(key=lambda z: z.pillar.rank if z.pillar else math.inf)
    _pin_must_visits(zones, activities, per_day)
    _rescue(zones, activities, days, per_day, zone_slack_km(bubbles))
    return zones + [DayZone() for _ in range(days - len(zones))]
