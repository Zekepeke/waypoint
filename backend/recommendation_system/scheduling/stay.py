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

from dataclasses import replace
from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.domain import Bubble, ResolvedStop, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.day_clock import DayClock
from recommendation_system.scheduling.regions import DayZone, plan_day_zones, zone_slack_km
from recommendation_system.scheduling.timing import nearest_neighbor_order, sunday_weekday, visit_minutes
from recommendation_system.scheduling.weather_rules import is_forecast, outdoor_share, rain_chance
from recommendation_system.schemas import Activity, Day, DayReason, DayReasonCode, DayWeather, SectionOut


Timed = tuple[list[Activity], list[ScoredCandidate], list[ScoredCandidate]]


def time_stay_day(
    day: date, items: list[ScoredCandidate], ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
    pinned_meals: Optional[list[ScoredCandidate]] = None, pillar: Optional[ScoredCandidate] = None,
    weather: Optional[DayWeather] = None,
) -> Timed:
    """(activities, placed, unplaced). Places that need a long wait to open are retried at the end.

    The day goes nearest-neighbor from its best place. When that leaves out the day's pillar (it opens later and the
    rest took its hours: a museum at 10 after the morning went to towers), other orders are tried: the pillar first,
    waiting for it to open; or quick visits that fit before it opens, then the pillar, then the rest. The one that
    keeps the pillar and the most of the best places wins."""
    plain = _time_in_order(day, nearest_neighbor_order(items), ctx, meal_pool, pinned_meals, weather=weather)
    if pillar is None or pillar not in plain[2]:
        return plain
    saved = _meal_state(ctx, meal_pool, pinned_meals)
    best_order: Optional[list[ScoredCandidate]] = None
    best_value = _value(plain, pillar)
    for order in _orders_around(pillar, items, ctx):
        saved.restore()
        timed = _time_in_order(day, order, ctx, meal_pool, pinned_meals, wait_for=pillar, weather=weather)
        if pillar not in timed[2] and _value(timed, pillar) > best_value:
            best_order, best_value = order, _value(timed, pillar)
    saved.restore()
    if best_order is None:
        return _time_in_order(day, nearest_neighbor_order(items), ctx, meal_pool, pinned_meals, weather=weather)
    return _time_in_order(day, best_order, ctx, meal_pool, pinned_meals, wait_for=pillar, weather=weather)


def _value(timed: Timed, pillar: ScoredCandidate) -> tuple[bool, int, float]:
    placed = timed[1]
    return (pillar in placed, sum(sc.candidate.must_visit for sc in placed), sum(sc.score for sc in placed))


def _nearest_from(first: ScoredCandidate, items: list[ScoredCandidate]) -> list[ScoredCandidate]:
    route, remaining = [first], [sc for sc in items if sc is not first]
    while remaining:
        here = route[-1].place.location
        nxt = min(remaining, key=lambda sc: geo.haversine_km(here, sc.place.location))
        remaining.remove(nxt)
        route.append(nxt)
    return route


def _orders_around(pillar: ScoredCandidate, items: list[ScoredCandidate], ctx: PlanContext) -> list[list[ScoredCandidate]]:
    """Orders that put the pillar before the places that would take its hours."""
    rest = [sc for sc in items if sc is not pillar]
    first = _nearest_from(pillar, items)  # the pillar first (waiting for it to open), then around it
    quick = [sc for sc in rest if visit_minutes(sc, ctx.config) <= ctx.config.schedule.quick_visit_min]
    before = _nearest_from(quick[0], quick) if quick else []  # quick visits while it isn't open yet
    after = [sc for sc in _nearest_from(pillar, items) if sc not in before]
    return [before + after, first] if before else [first]  # on a tie, the one that uses the morning


class _MealState:
    def __init__(self, ctx: PlanContext, meals: list[ScoredCandidate]) -> None:
        self.ctx, self.used = ctx, set(ctx.used_meals)
        self.status = [(m, m.status, m.scheduled_date) for m in meals]

    def restore(self) -> None:
        self.ctx.used_meals = set(self.used)
        for m, status, when in self.status:
            m.status, m.scheduled_date = status, when


def _meal_state(ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
                pinned: Optional[list[ScoredCandidate]]) -> _MealState:
    """What timing a day with real meals changes (the restaurants it uses), to undo for the next order tried."""
    return _MealState(ctx, list(meal_pool or []) + list(pinned or []))


def _time_in_order(
    day: date, order: list[ScoredCandidate], ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
    pinned_meals: Optional[list[ScoredCandidate]], wait_for: Optional[ScoredCandidate] = None,
    weather: Optional[DayWeather] = None,
) -> Timed:
    """Visits in `order`; one that would mean a long wait to open is retried at the end, except `wait_for` (a
    pillar placed where it should go), which is waited for."""
    day_clock = DayClock(day, ctx, meal_pool, pinned_meals, weather)
    day_clock.start_day(order[0].place.location if order else None)
    placed: list[ScoredCandidate] = []
    deferred: list[ScoredCandidate] = []
    for sc in order:
        wait = None if sc is wait_for else ctx.config.schedule.max_wait_min
        if day_clock.try_visit(sc, ctx.sleep, wait) is not None:
            placed.append(sc)
        else:
            deferred.append(sc)
    if day in ctx.fixed_blocks:
        unplaced = day_clock.retry_around_blocks(deferred, ctx.sleep)
    else:
        unplaced = [sc for sc in deferred if day_clock.try_visit(sc, ctx.sleep, None) is None]
    placed += [sc for sc in deferred if sc not in unplaced]
    day_clock.finish_meals()
    return day_clock.activities, placed, unplaced


def _within(picks: list[ScoredCandidate], cap: int) -> list[ScoredCandidate]:
    """A short day's starting picks (pillar first) cut down to `cap`: every must-visit stays, then the others in
    order while there's room."""
    if len(picks) <= cap:
        return picks
    musts = sum(1 for sc in picks if sc.candidate.must_visit)
    room = max(0, cap - musts)
    out: list[ScoredCandidate] = []
    for sc in picks:
        if sc.candidate.must_visit:
            out.append(sc)
        elif room > 0:
            out.append(sc)
            room -= 1
    return out


class _DayGroups:
    """Which places go on which day, checked for feasibility with placeholder meals.
    A place only joins a day whose zone reaches it, so days stay in their part of the city."""

    def __init__(self, dates: list[date], zones: list[DayZone], slack_km: float, ctx: PlanContext,
                 weathers: Optional[list[Optional[DayWeather]]] = None) -> None:
        self.dates = dates
        self.weathers = weathers or [None] * len(dates)
        self.zones = zones
        self.slack_km = slack_km
        self.ctx = ctx
        # How many activities each day gets: fewer on a day the traveler lands (PlanContext.activities_on).
        self.caps = [ctx.activities_on(d) for d in dates]
        self.groups: list[list[ScoredCandidate]] = [
            list(zone.picks) if cap >= ctx.activities_per_day else _within(list(zone.picks), cap)
            for zone, cap in zip(zones, self.caps)]

    @property
    def full(self) -> bool:
        return all(len(g) >= cap for g, cap in zip(self.groups, self.caps))

    def retime(self, i: int) -> list[ScoredCandidate]:
        """Re-time day i, keep what fits, return what doesn't. The day's pillar is the last thing to go: its weakest
        other places make way for it first."""
        pillar = self.zones[i].pillar
        _, placed, unplaced = time_stay_day(self.dates[i], self.groups[i], self.ctx, None, pillar=pillar,
                                            weather=self.weathers[i])
        if pillar is not None and pillar in unplaced:
            group = list(self.groups[i])
            for weakest in evictable(group, pillar):
                if weakest is pillar:
                    break
                group.remove(weakest)
                _, kept, left = time_stay_day(self.dates[i], group, self.ctx, None, pillar=pillar,
                                              weather=self.weathers[i])
                if pillar in kept:
                    placed, unplaced = kept, [sc for sc in self.groups[i] if sc not in kept]
                    break
        self.groups[i] = placed
        return unplaced

    def try_add(self, i: int, sc: ScoredCandidate) -> bool:
        """Add sc to day i if it has room, its zone reaches sc, and it can still be timed with it.
        A must-visit needs neither room nor reach."""
        must = sc.candidate.must_visit
        if not must and len(self.groups[i]) >= self.caps[i]:
            return False
        if not must and not self.zones[i].reaches(sc.place.location, self.slack_km):
            return False
        _, placed, unplaced = time_stay_day(self.dates[i], self.groups[i] + [sc], self.ctx, None,
                                            pillar=self.zones[i].pillar, weather=self.weathers[i])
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
                _, placed, unplaced = time_stay_day(self.dates[i], group, self.ctx, None, pillar=self.zones[i].pillar,
                                                    weather=self.weathers[i])
                if not unplaced:
                    self.groups[i] = placed
                    return True
        return False


def _open_that_day(sc: Optional[ScoredCandidate], day: date) -> bool:
    """Whether a place opens at all on `day` (unknown hours: yes)."""
    if sc is None:
        return True
    periods = sc.place.opening_periods or sc.place.usual_periods
    if not periods:
        return True
    weekday = sunday_weekday(day)
    return any(p.get("close") is None or (p.get("open") or {}).get("day") == weekday for p in periods)


def _best_zones_to_longest_days(zones: list[DayZone], dates: list[date], ctx: PlanContext) -> list[DayZone]:
    """The sections (best pillar first) handed out so the days with the most hours get the best: a day the traveler
    lands in the afternoon gets a lighter part of the city, not the trip's headline sight it has no time for. With
    every day the same length, the order is unchanged."""
    hours = [ctx.sleep - ctx.wake_on(d) for d in dates]
    if len(set(hours)) <= 1:
        return zones
    longest_first = sorted(range(len(dates)), key=lambda i: -hours[i])  # stable: date order among equals
    out: list[DayZone] = list(zones)
    for zone, i in zip(zones, longest_first):
        out[i] = zone
    return out


def _days_their_pillars_are_open(zones: list[DayZone], dates: list[date]) -> list[DayZone]:
    """The days' sections in an order where each pillar is open on its day: which date gets which part of the city
    is free, so a museum closed on Mondays isn't the pillar of the Monday (and left out of the trip). When no other day
    can take the section (a short stay, its other pillars shut that day too), the day is built around the section's
    best place open that day instead."""
    zones = list(zones)
    for i, d in enumerate(dates):
        if _open_that_day(zones[i].pillar, d):
            continue
        for j in range(len(zones)):
            if j != i and _open_that_day(zones[i].pillar, dates[j]) and _open_that_day(zones[j].pillar, d):
                zones[i], zones[j] = zones[j], zones[i]
                break
        else:
            zone = zones[i]
            open_today = [sc for sc in zone.places if sc is not zone.pillar and _open_that_day(sc, d)]
            if zone.pillar is not None and open_today:
                pillar = max(open_today, key=lambda sc: sc.score)
                zones[i] = replace(zone, pillar=pillar,
                                   picks=[pillar, *(sc for sc in zone.picks if sc is not pillar)])
    return zones


def _drier_days_for_outdoor_zones(zones: list[DayZone], dates: list[date], weathers: list[Optional[DayWeather]],
                                  ctx: PlanContext) -> list[DayZone]:
    """A date the forecast says will rain (swap_rain_chance or more) trades its day for the day of a drier forecast
    date at the same stop that is more indoors, the most outdoor rainy dates first. Run after
    _days_their_pillars_are_open and never undoing it: both pillars, and every must-visit picked, must be open on
    their new dates, nor _best_zones_to_longest_days: only days of the same length trade (a day the traveler lands
    keeps its lighter section). Typical days (no forecast) never trade, nor does a date with a pinned item."""
    cfg = ctx.config
    threshold = cfg.weather.swap_rain_chance
    zones = list(zones)

    def movable(i: int) -> bool:
        return is_forecast(weathers[i]) and dates[i] not in ctx.fixed_blocks

    def open_on(zone: DayZone, d: date) -> bool:
        return _open_that_day(zone.pillar, d) and all(_open_that_day(sc, d) for sc in zone.picks if sc.candidate.must_visit)

    def share(i: int) -> float:
        return outdoor_share(zones[i].picks, cfg)

    rainy = sorted((i for i in range(len(dates)) if movable(i) and rain_chance(weathers[i]) >= threshold),
                   key=lambda i: (-share(i), -rain_chance(weathers[i]), i))
    traded: set[int] = set()
    for i in rainy:
        if i in traded or share(i) == 0:
            continue
        drier = [j for j in range(len(dates))
                 if j != i and j not in traded and movable(j) and rain_chance(weathers[j]) < threshold
                 and ctx.wake_on(dates[j]) == ctx.wake_on(dates[i])  # never onto a shorter landing day
                 and share(j) < share(i) and open_on(zones[i], dates[j]) and open_on(zones[j], dates[i])]
        if not drier:
            continue
        j = max(drier, key=lambda j: (share(i) - share(j), -rain_chance(weathers[j]), -j))
        zones[i], zones[j] = zones[j], zones[i]
        traded |= {i, j}
        ctx.weather_swaps[dates[i]], ctx.weather_swaps[dates[j]] = dates[j], dates[i]
        moved = DayReason(code=DayReasonCode.RAIN_MOVED, params={
            "from": dates[i].isoformat(), "to": dates[j].isoformat(), "chance": round(rain_chance(weathers[i]))})
        for d in (dates[i], dates[j]):
            ctx.day_reasons.setdefault(d, []).append(moved)
    return zones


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
    zones = _days_their_pillars_are_open(_best_zones_to_longest_days(zones, dates, ctx), dates)
    weathers = [ctx.weather_on(stop.index, d) for d in dates]
    if any(weathers):
        zones = _drier_days_for_outdoor_zones(zones, dates, weathers, ctx)
    plan = _DayGroups(dates, zones, zone_slack_km(bubbles), ctx, weathers)

    leftovers = [sc for i in range(len(dates)) for sc in plan.retime(i)]
    for sc in sorted(leftovers, key=lambda s: (not s.candidate.must_visit, s.rank)):
        (plan.place_must_visit if sc.candidate.must_visit else plan.place_anywhere)(sc)

    # Backfill thin days: first from the day's own section, nearest its pillar first...
    chosen = {id(sc) for group in plan.groups for sc in group} | {id(sc) for sc in leftovers}
    for i, zone in enumerate(zones):
        for sc in zone.places:
            if len(plan.groups[i]) >= plan.caps[i]:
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
        acts, placed, unplaced = time_stay_day(d, group, ctx, meals, pinned[i], pillar=zones[i].pillar,
                                               weather=weathers[i])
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
            acts, placed, unplaced = time_stay_day(d, group, ctx, meals, pinned[i], pillar=zones[i].pillar,
                                                   weather=weathers[i])
        for sc in placed:
            sc.status = "scheduled"
            sc.scheduled_date = d.isoformat()
        zone = zones[i]
        reasons = [*ctx.day_reasons.get(d, []), *ctx.rule_reasons.get(d, []), *ctx.placement_reasons.get(d, [])]
        if weathers[i] is not None and weathers[i].source == "typical":  # planned by what the date is usually like
            reasons.append(DayReason(code=DayReasonCode.TYPICAL_WEATHER))
        days.append(Day(date=d, day_index=day_index_start + i, kind="explore", reasons=reasons,
                        stop_index=stop.index, stop_name=stop.name, activities=acts,
                        pillar_place_id=zone.pillar.place.id if zone.pillar else None,
                        pillar_name=zone.pillar.place.name if zone.pillar else None,
                        section=SectionOut(bubbles=zone.bubbles, places=len(zone.places),
                                           reach_km=round(zone.reach_km, 2)) if zone.pillar else None,
                        # the weather it was planned with, kept so one day can be planned again from it
                        weather=weathers[i].model_copy(deep=True) if weathers[i] is not None else None))
    return days
