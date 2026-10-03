"""Stay days: a destination trip, or the days spent at a road-trip stop.

1. group the stop's bubbles into one section per day; each section's best place is that day's pillar,
   and the day starts with the pillar and the best places around it (scheduling/regions.py)
2. order each day nearest-neighbor and walk the clock from breakfast, honoring opening hours
3. anything that doesn't fit is tried on another day whose section reaches it; empty slots go to the
   day's own section (nearest the pillar first), then to places just past its edge
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.domain import Bubble, ResolvedStop, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.day_clock import DayClock
from recommendation_system.scheduling.regions import DayZone, plan_day_zones, zone_slack_km
from recommendation_system.scheduling.timing import nearest_neighbor_order
from recommendation_system.schemas import Activity, Day, SectionOut


def time_stay_day(
    day: date, items: list[ScoredCandidate], ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]]
) -> tuple[list[Activity], list[ScoredCandidate], list[ScoredCandidate]]:
    """(activities, placed, unplaced). Places that need a long wait to open are retried at the end."""
    order = nearest_neighbor_order(items)
    day_clock = DayClock(day, ctx, meal_pool)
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
        """Add sc to day i if it has room, its zone reaches sc, and it can still be timed with it."""
        if len(self.groups[i]) >= self.ctx.activities_per_day:
            return False
        if not self.zones[i].reaches(sc.place.location, self.slack_km):
            return False
        _, placed, unplaced = time_stay_day(self.dates[i], self.groups[i] + [sc], self.ctx, None)
        if unplaced:
            return False
        self.groups[i] = placed
        return True

    def place_anywhere(self, sc: ScoredCandidate) -> bool:
        """Add sc to the nearest day that has room, reaches it, and can still be timed with it."""
        def distance(i: int) -> float:
            return min((geo.haversine_km(sc.place.location, o.place.location) for o in self.groups[i]), default=0)

        return any(self.try_add(i, sc) for i in sorted(range(len(self.dates)), key=distance))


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
    for sc in sorted(leftovers, key=lambda s: s.rank):
        plan.place_anywhere(sc)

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

    days: list[Day] = []
    for i, d in enumerate(dates):
        acts, placed, _ = time_stay_day(d, plan.groups[i], ctx, meals)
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
