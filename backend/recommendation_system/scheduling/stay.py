"""Stay days: a destination trip, or the days spent at a road-trip stop.

1. group the stop's bubbles into one section per day; each section's best place is that day's pillar,
   and the day starts with the pillar and the best places around it (scheduling/regions.py)
2. order each day nearest-neighbor and walk the clock from breakfast, honoring opening hours
3. anything that doesn't fit is tried on another day whose section reaches it; empty slots go to the
   day's own section (nearest the pillar first), then to places just past its edge
Must-visits are never dropped: they may go over the pace and reach any day, and when a day can't be
timed with one, its weakest other places make way. Must-visit restaurants are pinned to a day's meals.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.domain import Bubble, ResolvedStop, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.day_clock import DayClock
from recommendation_system.scheduling.regions import DayZone, plan_day_zones, zone_slack_km
from recommendation_system.scheduling.timing import nearest_neighbor_order, sunday_weekday
from recommendation_system.schemas import Activity, Day, SectionOut


def time_stay_day(
    day: date, items: list[ScoredCandidate], ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
    pinned_meals: Optional[list[ScoredCandidate]] = None,
) -> tuple[list[Activity], list[ScoredCandidate], list[ScoredCandidate]]:
    """(activities, placed, unplaced). Places that need a long wait to open are retried at the end."""
    order = nearest_neighbor_order(items)
    day_clock = DayClock(day, ctx, meal_pool, pinned_meals)
    day_clock.start_day(order[0].place.location if order else None)
    placed: list[ScoredCandidate] = []
    deferred: list[ScoredCandidate] = []
    for sc in order:
        if day_clock.try_visit(sc, ctx.sleep, ctx.config.schedule.max_wait_min) is not None:
            placed.append(sc)
        else:
            deferred.append(sc)
    unplaced = [sc for sc in deferred if day_clock.try_visit(sc, ctx.sleep, None) is None]
    placed += [sc for sc in deferred if sc not in unplaced]
    day_clock.finish_meals()
    return day_clock.activities, placed, unplaced


class _DayGroups:
    """Which places go on which day, checked for feasibility with placeholder meals.
    A place only joins a day whose zone reaches it, so days stay in their part of the city."""

    def __init__(self, dates: list[date], zones: list[DayZone], slack_km: float, ctx: PlanContext) -> None:
        self.dates = dates
        self.zones = zones
        self.slack_km = slack_km
        self.ctx = ctx
        self.groups: list[list[ScoredCandidate]] = [list(zone.picks) for zone in zones]

    @property
    def full(self) -> bool:
        return all(len(g) >= self.ctx.activities_per_day for g in self.groups)

    def retime(self, i: int) -> list[ScoredCandidate]:
        """Re-time day i, keep what fits, return what doesn't."""
        _, placed, unplaced = time_stay_day(self.dates[i], self.groups[i], self.ctx, None)
        self.groups[i] = placed
        return unplaced

    def try_add(self, i: int, sc: ScoredCandidate) -> bool:
        """Add sc to day i if it has room, its zone reaches sc, and it can still be timed with it.
        A must-visit needs neither room nor reach."""
        must = sc.candidate.must_visit
        if not must and len(self.groups[i]) >= self.ctx.activities_per_day:
            return False
        if not must and not self.zones[i].reaches(sc.place.location, self.slack_km):
            return False
        _, placed, unplaced = time_stay_day(self.dates[i], self.groups[i] + [sc], self.ctx, None)
        if unplaced:
            return False
        self.groups[i] = placed
        return True

    def _distance(self, sc: ScoredCandidate, i: int) -> float:
        return min((geo.haversine_km(sc.place.location, o.place.location) for o in self.groups[i]), default=0)

    def place_anywhere(self, sc: ScoredCandidate) -> bool:
        """Add sc to the nearest day that has room, reaches it, and can still be timed with it."""
        return any(self.try_add(i, sc) for i in sorted(range(len(self.dates)), key=lambda i: self._distance(sc, i)))

    def place_must_visit(self, sc: ScoredCandidate) -> bool:
        """A must-visit goes on the nearest day it can be timed on, making way by dropping that day's weakest
        other places (the pillar last) if it has to."""
        if self.place_anywhere(sc):
            return True
        for i in sorted(range(len(self.dates)), key=lambda i: self._distance(sc, i)):
            group = self.groups[i] + [sc]
            for weakest in evictable(group, self.zones[i].pillar):
                group.remove(weakest)
                _, placed, unplaced = time_stay_day(self.dates[i], group, self.ctx, None)
                if not unplaced:
                    self.groups[i] = placed
                    return True
        return False


def evictable(group: list[ScoredCandidate], pillar: Optional[ScoredCandidate]) -> list[ScoredCandidate]:
    """What a day can drop to make way for a must-visit: its other places, weakest first, the pillar last."""
    others = [sc for sc in group if not sc.candidate.must_visit]
    return sorted(others, key=lambda sc: (sc is pillar, sc.score, -sc.rank))


def _pin_meals(dates: list[date], groups: list[list[ScoredCandidate]], meals: list[ScoredCandidate],
               ctx: PlanContext) -> list[list[ScoredCandidate]]:
    """Must-visit restaurants and cafes, each pinned to the nearest day it's open for one of its meals
    (at most one per meal a day)."""
    pinned: list[list[ScoredCandidate]] = [[] for _ in dates]
    windows = ctx.meal_windows()
    for sc in (m for m in meals if m.candidate.must_visit):
        def distance(i: int) -> float:
            return min((geo.haversine_km(sc.place.location, o.place.location) for o in groups[i]), default=0)
        for i in sorted(range(len(dates)), key=distance):
            fits = [w for _, w in windows if sc.category in w.categories
                    and sc.place.is_open_for(sunday_weekday(dates[i]), w.earliest, w.earliest + w.duration_min)]
            if fits and len(pinned[i]) < len(windows):
                pinned[i].append(sc)
                break
    return pinned


def plan_stay(
    dates: list[date],
    stop: ResolvedStop,
    bubbles: list[Bubble],
    activities: list[ScoredCandidate],
    meals: list[ScoredCandidate],
    ctx: PlanContext,
    day_index_start: int,
) -> list[Day]:
    if not dates:
        return []
    per_day = ctx.activities_per_day
    zones = plan_day_zones(activities, bubbles, len(dates), per_day, ctx.config)
    plan = _DayGroups(dates, zones, zone_slack_km(bubbles), ctx)

    leftovers = [sc for i in range(len(dates)) for sc in plan.retime(i)]
    for sc in sorted(leftovers, key=lambda s: (not s.candidate.must_visit, s.rank)):
        (plan.place_must_visit if sc.candidate.must_visit else plan.place_anywhere)(sc)

    # Backfill thin days: first from the day's own section, nearest its pillar first...
    chosen = {id(sc) for group in plan.groups for sc in group} | {id(sc) for sc in leftovers}
    for i, zone in enumerate(zones):
        for sc in zone.places:
            if len(plan.groups[i]) >= per_day:
                break
            if id(sc) not in chosen and plan.try_add(i, sc):
                chosen.add(id(sc))

    # ...then with the next-best places just past its edge (never across the city).
    backups = [sc for sc in activities if id(sc) not in chosen][: len(dates) * per_day * 2]
    for sc in backups:
        if plan.full:
            break
        plan.place_anywhere(sc)

    pinned = _pin_meals(dates, plan.groups, meals, ctx)
    days: list[Day] = []
    for i, d in enumerate(dates):
        group = list(plan.groups[i])
        acts, placed, unplaced = time_stay_day(d, group, ctx, meals, pinned[i])
        # Real meals can take longer to reach than the placeholders used so far: make way for must-visits.
        for weakest in evictable(group, zones[i].pillar):
            if not any(sc.candidate.must_visit for sc in unplaced):
                break
            eaten = {a.place_id for a in acts if a.is_meal and a.place_id}
            ctx.used_meals -= eaten
            for m in meals:
                if m.place.id in eaten:
                    m.status, m.scheduled_date = "suggested", None
            group.remove(weakest)
            acts, placed, unplaced = time_stay_day(d, group, ctx, meals, pinned[i])
        for sc in placed:
            sc.status = "scheduled"
            sc.scheduled_date = d.isoformat()
        zone = zones[i]
        days.append(Day(date=d, day_index=day_index_start + i, kind="explore",
                        stop_index=stop.index, stop_name=stop.name, activities=acts,
                        pillar_place_id=zone.pillar.place.id if zone.pillar else None,
                        pillar_name=zone.pillar.place.name if zone.pillar else None,
                        section=SectionOut(bubbles=zone.bubbles, places=len(zone.places),
                                           reach_km=round(zone.reach_km, 2)) if zone.pillar else None))
    return days
