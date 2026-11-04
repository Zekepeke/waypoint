"""Road-trip days: the drive spread over the trip, with stops spaced along the route.

How the days split (allocate_days): every location the traveler added is a stop with at least
min_days_per_stop nights, so the trip falls into legs, each a drive plus the stay where it ends, and each leg
is planned like a small trip of its own:
1. Driving needs ceil(drive hours / max per day) days per leg, plus the stay. Not enough days for every
   leg's minimum is TripTooShort.
2. Spare days are shared between the legs by how long the drive is and how much there is to do where it ends.
3. Within a leg they lengthen the stay at its end; a leg with no stay (a drive home) hands them to the stay
   with the most to do. The drive is never slowed to fill days.
4. An added stop's stay is capped at 2/3 of the main destination's (the end of a one-way trip, a round trip's
   turning point); what is over the cap goes to the main destination, so more added stops share the same days.

Where each driving day ends (place_overnights): as far as the daily maximum allows, at the best-served town
(hotels and restaurants found along the road) within overnight_flex_min of driving before that point. A day
with must-visit stops drives less by the time they take, as far as the days after can make it up.

A driving day (_drive_day):
- stops: the day's road is cut into one window per stop_every_min[stopFrequency] minutes of driving and
  each window takes its best place scoring min_stop_score or more, so stops are spaced along the drive, a
  city we pass through fills one window, not the day, and nothing good means driving straight through;
  stops are kept short (max_stop_min, longer for top sights); a stopping spot passed without days of its
  own still gets its best place;
- lunch and dinner balance quality and timing (_pick_road_meal) and are visited in road order with the
  other stops; dinner is in town when the day ends in one in time;
- day 1 starts with breakfast in the starting city, and its must-visits; nothing else is planned there; the
  final arrival ends with destination_activities when the destination gets no days of its own;
- stops are dropped, weakest first, until the day ends by bedtime.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import date
from typing import Callable, Optional, Protocol

from app.errors import TripTooShort
from recommendation_system import geo
from recommendation_system.config import MealWindow
from recommendation_system.domain import LatLng, RouteLeg, ScoredCandidate, SearchPool, driving_days
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.stay import plan_stay
from recommendation_system.scheduling.timing import (
    earliest_open,
    sunday_weekday,
    placeholder_meal,
    round_up,
    to_activity,
    travel_minutes,
    visit_minutes,
)
from recommendation_system.schemas import Activity, Day, LatLngOut, LegOut

ON_THE_ROAD = "{} on the road"


class Pools(Protocol):
    """Eligible places by segment ("route", "start", "end", "stop:<i>"), best first."""

    def activities(self, name: str) -> list[ScoredCandidate]: ...

    def meals(self, name: str) -> list[ScoredCandidate]: ...


@dataclass
class Stretch:
    """Road between two places the trip stops at (route positions), driven over `days` days."""

    from_pos: int
    to_pos: int
    minutes: float
    km_from: float
    km_to: float
    days: int = 0


def _min_days(minutes: float, max_minutes: float, overrun_min: float = 0.0) -> int:
    return driving_days(minutes, max_minutes, overrun_min)


def _stretches(stays: dict[int, int], order: list[int], legs: list[RouteLeg], km: list[float],
               quick: frozenset[int] = frozenset()) -> list[Stretch]:
    """The road cut at every stop with a stay, and at the quick (same-day) stops, where the traveler sleeps."""
    position = {stop: pos for pos, stop in enumerate(order) if 0 < pos < len(order) - 1}
    cuts = sorted({0, len(order) - 1} | {position[s] for s, d in stays.items() if d > 0 and s in position}
                  | {position[s] for s in quick if s in position})
    return [Stretch(a, b, sum(leg.duration_min for leg in legs[a:b]), km[a], km[b]) for a, b in zip(cuts, cuts[1:])]


def allocate_days(
    total: int, order: list[int], legs: list[RouteLeg], spots: list[int], destination: Optional[int],
    attractiveness: dict[int, float], ctx: PlanContext, required: Optional[set[int]] = None,
) -> tuple[dict[int, int], list[Stretch]]:
    """(nights at each stopping spot / the destination, the drive's stretches with their days).

    `required` are the stops the traveler chose (default: all of them): each gets a stay, which cuts the road
    there. Stops that aren't (a round trip's return anchor) are only driven past."""
    cfg = ctx.config.road_trip
    max_minutes = ctx.max_drive_hours * 60
    km = [0.0]
    for leg in legs:
        km.append(km[-1] + leg.distance_km)
    stopping = set(spots) | ({destination} if destination is not None else set())
    stays = {s: 0 for s in stopping}
    for s in stopping if required is None else stopping & required:
        stays[s] = cfg.min_days_per_stop

    quick: set[int] = set()

    def needed() -> int:
        return sum(_min_days(st.minutes, max_minutes, cfg.drive_overrun_min)
                   for st in _stretches(stays, order, legs, km, frozenset(quick))) + sum(stays.values())

    if needed() > total:
        # Not enough days for a full day at every added stop: the ones the traveler can reach in a short drive
        # from where the day starts become same-day visits (sights, then the night there), least appealing first.
        position = {stop: pos for pos, stop in enumerate(order) if 0 < pos < len(order) - 1}
        close = [s for s in stays if stays[s] > 0 and s in position
                 and legs[position[s] - 1].duration_min <= cfg.quick_stop_max_drive_min]
        for s in sorted(close, key=lambda s: (attractiveness.get(s, 0.0), -s)):
            stays[s] = 0
            quick.add(s)
            if needed() <= total:
                break
        if needed() > total:
            raise TripTooShort()
    # Stops we added ourselves (a round trip's return anchor) only get a stay the traveler's own stops leave room for.
    for spot in sorted((s for s in stays if stays[s] == 0 and s not in quick),
                       key=lambda s: (-attractiveness.get(s, 0.0), s)):
        stays[spot] = cfg.min_days_per_stop
        if needed() > total:
            stays[spot] = 0

    stretches = _stretches(stays, order, legs, km, frozenset(quick))
    for st in stretches:
        st.days = _min_days(st.minutes, max_minutes, cfg.drive_overrun_min)
    ends = [order[st.to_pos] if stays.get(order[st.to_pos], 0) > 0 else None for st in stretches]

    # Each leg is its own small trip: the spare days are shared out by how long the drive is and how much
    # there is to do where it ends, then each leg spends its share by itself.
    top = max((attractiveness.get(e, 0.0) for e in ends if e is not None), default=0.0) or 1.0
    weights = [st.minutes / 60 + (0.0 if e is None else 4 + 8 * attractiveness.get(e, 0.0) / top)
               for st, e in zip(stretches, ends)]
    spare = total - sum(st.days for st in stretches) - sum(stays.values())
    shares = _share_out(spare, weights)

    leftover = 0
    for end, share in zip(ends, shares):
        if end is not None:  # spare days are for staying: the drive goes as far as it can each day
            stays[end] += share
        else:
            leftover += share
    stay_spots = [s for s in stays if stays[s] > 0 and attractiveness.get(s, 0.0) > 0]
    while leftover > 0 and stay_spots:  # a leg with nothing to spend them on: where there's the most to do
        best = max(stay_spots, key=lambda s: (attractiveness.get(s, 0.0) / (stays[s] + 1), -s))
        stays[best] += 1
        leftover -= 1
    while leftover > 0:  # nowhere to stay at all: slow the drive
        max(stretches, key=lambda st: (st.minutes / st.days, -st.from_pos)).days += 1
        leftover -= 1
    _cap_added_stays(stays, order, km, destination)
    return stays, stretches


STAY_SHARE_OF_MAIN = 2 / 3  # an added stop is suggested at most this much of the main destination's stay


def _cap_added_stays(stays: dict[int, int], order: list[int], km: list[float], destination: Optional[int]) -> None:
    """An added stop's stay is at most 2/3 of the main destination's (never below its one required night). The main
    destination is where a one-way trip ends, or a round trip's turning point (the stop halfway along the drive).
    Days over the cap go to the main destination, which raises the cap, so every stop added shares what is
    left and the cap follows the destination's stay as the trip changes."""
    main = destination
    if main is None:
        stopping = [(abs(km[pos] - km[-1] / 2), s) for pos, s in enumerate(order) if 0 < pos < len(order) - 1
                    and stays.get(s, 0) > 0]
        if not stopping:
            return
        main = min(stopping)[1]
    if stays.get(main, 0) <= 0:
        return
    while True:
        cap = max(1, int(STAY_SHARE_OF_MAIN * stays[main] + 1e-9))
        over = [s for s, n in stays.items() if s != main and n > cap]
        if not over:
            return
        worst = max(over, key=lambda s: (stays[s], -s))
        stays[worst] -= 1
        stays[main] += 1


def _share_out(count: int, weights: list[float]) -> list[int]:
    """count split in proportion to weights, whole numbers that add up to count (largest remainder)."""
    total = sum(weights)
    if count <= 0 or not weights:
        return [0] * len(weights)
    exact = [count * w / total for w in weights] if total > 0 else [count / len(weights)] * len(weights)
    shares = [int(x) for x in exact]
    by_remainder = sorted(range(len(weights)), key=lambda k: (-(exact[k] - shares[k]), k))
    for k in by_remainder[: count - sum(shares)]:
        shares[k] += 1
    return shares


@dataclass
class Overnight:
    """Where a driving day ends out on the road."""

    km: float
    name: Optional[str] = None  # the town, from its hotels' addresses; None if no hotels were found near
    location: Optional[LatLng] = None


def _town_name(sc: ScoredCandidate) -> Optional[str]:
    """The town a place is in: OSM's city/town/village, else the city from a US-style formatted address
    ("2601 I-40, Amarillo, TX 79118, USA" -> "Amarillo")."""
    if sc.place.town:
        return sc.place.town
    parts = [p.strip() for p in (sc.place.address or "").split(",")]
    return parts[-3] if len(parts) >= 3 and parts[-3] else None


def _town_strength(km: float, lodging: list[ScoredCandidate], meals: list[ScoredCandidate], radius: float) -> float:
    """How well a spot on the road is served for the night: its hotels (well-documented and famous ones count
    more) and, as a sign of a real town, its restaurants."""
    hotels = sum(1 + 0.5 * bool(sc.place.website) + math.log1p(sc.place.notability)
                 for sc in lodging if abs(_along(sc) - km) <= radius)
    return hotels + 0.2 * sum(1 for sc in meals if abs(_along(sc) - km) <= radius)


def _along(sc: ScoredCandidate) -> float:
    return sc.candidate.along_route_km or 0.0


def place_overnights(
    stretch: Stretch, lodging: list[ScoredCandidate], meals: list[ScoredCandidate], ctx: PlanContext,
    must_stops: Optional[list[ScoredCandidate]] = None,
) -> list[Overnight]:
    """Where each driving day of a stretch ends: as far as the daily maximum allows, at the best-served town
    (hotels, restaurants) within overnight_flex_min of driving before that point. A day with must-visit stops
    drives less by the time they take, as far as the remaining days can make it up. When the stretch has days
    to spare (it was slowed to fill them), the drive is spread equally instead."""
    cfg = ctx.config.road_trip
    span = stretch.km_to - stretch.km_from
    if stretch.days <= 1 or span <= 0:
        return []
    rate = stretch.minutes / span  # driving minutes per km
    max_minutes = ctx.max_drive_hours * 60
    if stretch.days < math.ceil(stretch.minutes / max_minutes - 1e-9):
        # Given fewer days than a strict split would take (allocate_days allows a little overrun rather than a stub
        # day): each drives its share of that overrun longer. Otherwise the daily maximum holds.
        max_minutes += cfg.drive_overrun_min / stretch.days
    max_km = max_minutes / rate
    flex_km = cfg.overnight_flex_min / rate
    nights: list[Overnight] = []
    prev = stretch.km_from
    def stop_minutes(lo: float, hi: float) -> float:
        """Time the must-visit stops between lo and hi (route km) take out of a day's driving."""
        return sum(min(visit_minutes(sc, ctx.config),
                       cfg.max_highlight_stop_min if sc.candidate.landmark else cfg.max_stop_min)
                   for sc in must_stops or [] if lo < _along(sc) <= hi)

    for j in range(1, stretch.days):
        days_left = stretch.days - j + 1
        floor = stretch.km_to - max_km * (days_left - 1)  # the days after must still be able to finish
        greedy = days_left <= math.ceil((stretch.km_to - prev) / max_km - 1e-9)
        if greedy and days_left > 1:
            # Driving the maximum every day but the last can leave that one a stub (45 minutes and only meals):
            # then the days left share the drive equally instead.
            last = (stretch.km_to - prev) - max_km * (days_left - 1)
            greedy = last >= cfg.min_last_drive_share * max_km
        if greedy:
            reach = max_km
            for _ in range(2):  # the stops on the way take driving time away from the day
                reach = max((max_minutes - stop_minutes(prev, prev + reach)) / rate, max_km / 3)
            target = max(prev + reach, floor)
            lo = max(prev + 1, target - flex_km, floor)
            hi = min(stretch.km_to - 1, target, prev + max_km)
        else:
            # Equal days: of the time on the road (driving and the must-visit stops on it), so a day with a stop
            # drives that much less, as far as the days after can make it up.
            target = prev + (stretch.km_to - prev) / days_left
            for _ in range(2):
                ahead = stop_minutes(prev, stretch.km_to)
                today = stop_minutes(prev, target)
                share = ((stretch.km_to - prev) * rate + ahead) / days_left  # each day's minutes on the road
                target = prev + max((share - today) / rate, max_km / 3)
            target = max(target, floor)
            lo = max(prev + 1, target - flex_km, floor)
            hi = min(stretch.km_to - 1, target + flex_km, prev + max_km)
        options = [sc for sc in lodging if lo <= _along(sc) <= hi]
        if not options:
            km_at = min(target, stretch.km_to - 1)
            near = min(lodging, key=lambda sc: abs(_along(sc) - km_at), default=None)
            if near is not None and abs(_along(near) - km_at) <= 2 * flex_km:  # a pin for the map, if there is a town
                nights.append(Overnight(km=km_at, name=_town_name(near), location=near.place.location))
            else:
                nights.append(Overnight(km=km_at))
            prev = km_at
            continue

        def value(sc: ScoredCandidate) -> float:
            strength = _town_strength(_along(sc), lodging, meals, cfg.town_radius_km)
            return strength * (1 - 0.5 * abs(_along(sc) - target) / max(flex_km, 1e-6))

        best = max(options, key=lambda sc: (value(sc), -abs(_along(sc) - target)))
        nearby = [sc for sc in lodging if abs(_along(sc) - _along(best)) <= cfg.town_radius_km]
        named = max(nearby, key=lambda sc: (_town_name(sc) is not None, sc.place.notability, bool(sc.place.website)))
        nights.append(Overnight(km=_along(best), name=_town_name(named), location=named.place.location))
        prev = _along(best)
    return nights


@dataclass
class _Stop:
    sc: ScoredCandidate
    along_km: float
    off_km: float  # one-way distance from the road
    forced: bool = False  # never dropped: a must-visit, or the best place of a stopping spot passed without days
    meal: Optional[tuple[str, MealWindow]] = None  # a meal stop: (label, window)


class _RouteDay:
    """Walks one driving day: breakfast, optional sights in the starting city, the drive with its stops and
    meal stops in road order, optional sights and dinner at the destination."""

    def __init__(self, day: date, lo: float, hi: float, rate: float, ctx: PlanContext, short: bool = False) -> None:
        self.day = day
        self.ctx = ctx
        self.cfg = ctx.config
        self.short = short  # quick stops (short_stop_min), so a long drive still fits some
        self.t = float(ctx.wake)
        self.pos = lo
        self.lo, self.hi, self.rate = lo, hi, rate  # rate: driving minutes per km
        self.activities: list[Activity] = []
        self.placed: list[ScoredCandidate] = []
        self.used_meals = set(ctx.used_meals)
        self.eaten: set[str] = set()  # meal labels done today
        self.since = 0.0  # travel minutes since the last activity
        self.here: Optional[LatLng] = None  # set while in a city; None on the road

    # -- helpers --

    def _step(self) -> int:
        return self.cfg.travel.round_to_min

    def detour_min(self, off_km: float) -> int:
        km = off_km * self.cfg.travel.detour_factor
        return round_up(km / self.cfg.road_trip.detour_kmh * 60, self._step()) if km > 0.05 else 0

    def visit_min(self, sc: ScoredCandidate) -> int:
        """Stops on a driving day are kept short, longer for a top sight."""
        rt = self.cfg.road_trip
        if self.short:
            cap = rt.short_highlight_stop_min if sc.candidate.landmark else rt.short_stop_min
        else:
            cap = rt.max_highlight_stop_min if sc.candidate.landmark else rt.max_stop_min
        return min(visit_minutes(sc, self.cfg), cap)

    def meal_ok(self, sc: ScoredCandidate, window: MealWindow, start: float) -> bool:
        avoid = set(self.cfg.meals.avoid_types)
        return (sc.category in window.categories and sc.place.id not in self.used_meals
                and sc.place.primary_type not in avoid and not avoid.intersection(sc.place.types)
                and sc.place.is_open_for(sunday_weekday(self.day), int(start), int(start) + window.duration_min))

    def _record(self, sc: Optional[ScoredCandidate], label: str, start: float, end: float, is_meal: bool) -> None:
        travel = int(round(self.since))
        if sc is None:
            activity = placeholder_meal(label, int(start), int(end))
            activity.travel_minutes_from_previous = travel
        else:
            activity = to_activity(sc, int(start), int(end), travel, is_meal=is_meal)
            (self.used_meals.add(sc.place.id) if is_meal else self.placed.append(sc))
        if is_meal:
            self.eaten.add(label)
        self.activities.append(activity)
        self.since = 0.0
        self.t = end

    def placeholder(self, label: str, window: MealWindow) -> None:
        start = round_up(max(self.t, window.earliest), self._step())
        self._record(None, label, start, start + window.duration_min, is_meal=True)

    def overdue_meals(self, upcoming: float, planned: frozenset[str] | set[str] = frozenset()) -> None:
        """A meal with no stop planned (`planned`) is had on the road once its window opens, or before
        `upcoming` would carry us past it."""
        for label, window in self.ctx.meal_windows()[1:]:
            if label in self.eaten or label in planned or self.t > window.latest + self.cfg.road_trip.meal_flex_min:
                continue
            if self.t >= window.earliest or upcoming > window.latest:
                self.placeholder(ON_THE_ROAD.format(label), window)

    # -- moving --

    def drive_to(self, km: float) -> None:
        if km > self.pos and self.rate > 0:
            minutes = (km - self.pos) * self.rate
            self.t += minutes
            self.since += minutes
            self.pos = km

    def visit(self, stop: _Stop, planned_meals: set[str]) -> None:
        """Pull off the road to a stop. A meal stop waits for its (flexible) window; a sight must open within
        max_wait_min or it's skipped."""
        self.drive_to(stop.along_km)
        detour = self.detour_min(stop.off_km)
        if stop.meal is not None:
            label, window = stop.meal
            start = round_up(max(self.t + detour, window.earliest - self.cfg.road_trip.meal_flex_min), self._step())
            if label in self.eaten or not self.meal_ok(stop.sc, window, start):
                planned_meals.discard(label)  # had it already, or it's closed after all: a placeholder covers it
                return
            self.since += start - self.t
            self._record(stop.sc, label, start, start + window.duration_min, is_meal=True)
        else:
            duration = self.visit_min(stop.sc)
            self.overdue_meals(self.t + 2 * detour + duration, planned_meals)
            arrive = round_up(self.t + detour + (self.cfg.day.buffer_min if self.activities else 0), self._step())
            start = earliest_open(stop.sc, self.day, arrive, duration, self.ctx.sleep,
                                  self.cfg.schedule.open_check_step_min)
            if start is None or start - arrive > self.cfg.schedule.max_wait_min:
                return
            self.since += start - self.t
            self._record(stop.sc, "", start, start + duration, is_meal=False)
        self.since = detour  # back to the road
        self.t += detour

    # -- in a city (the start, a stopping spot, the destination) or the overnight town --

    def eat_in_city(self, label: str, window: MealWindow, pool: list[ScoredCandidate], here: LatLng) -> None:
        """Best-ranked open spot within schedule.meal_search_km of `here`, else the nearest; else a placeholder."""
        start = round_up(max(self.t, window.earliest), self._step())
        options = [sc for sc in pool if self.meal_ok(sc, window, start)]
        if not options:
            self._record(None, label, start, start + window.duration_min, is_meal=True)
            return
        if self.ctx.food_excluded:
            quick_types = {"fast_food", "cafe", "bakery", "sandwich", "bistro", "deli", "food_court", "convenience"}
            def distance_and_quickness(sc: ScoredCandidate) -> float:
                d = geo.haversine_km(here, sc.place.location)
                all_types = set([sc.place.primary_type] + list(sc.place.types or []))
                bonus = 0.5 if quick_types.intersection(all_types) else 0.0
                return max(0.0, d - bonus)
            spot = min(options, key=distance_and_quickness)
        elif self.ctx.food_preferred:
            search_radius = self.cfg.schedule.meal_search_km * 2.5
            near = [sc for sc in options if geo.haversine_km(here, sc.place.location) <= search_radius]
            spot = near[0] if near else min(options, key=lambda sc: geo.haversine_km(here, sc.place.location))
        else:
            near = [sc for sc in options if geo.haversine_km(here, sc.place.location) <= self.cfg.schedule.meal_search_km]
            spot = near[0] if near else min(options, key=lambda sc: geo.haversine_km(here, sc.place.location))
        self.since += travel_minutes(here, spot.place.location, self.cfg)
        start = round_up(max(self.t + self.since, window.earliest), self._step())
        self._record(spot, label, start, start + window.duration_min, is_meal=True)
        self.here = spot.place.location

    def eat_in_town(self, label: str, window: MealWindow, road_meals: list[ScoredCandidate], km: float,
                    morning: bool = False) -> None:
        """At an overnight on the road: the best open spot in town (within town_radius_km of km). In the morning
        (breakfast before driving on) never back the way the trip came, beyond breakfast_behind_km of where it
        slept; with nothing in town, the best one on the road ahead within breakfast_ahead_km, eaten on the way."""
        rt = self.cfg.road_trip
        start = round_up(max(self.t, window.earliest), self._step())
        radius = rt.town_radius_km
        behind = rt.breakfast_behind_km if morning else radius

        def in_town(sc: ScoredCandidate) -> bool:
            return -behind <= _along(sc) - km <= radius

        def on_the_way(sc: ScoredCandidate) -> bool:
            return morning and radius < _along(sc) - km <= rt.breakfast_ahead_km

        for wanted in (in_town, on_the_way):
            for sc in road_meals:
                if wanted(sc) and self.meal_ok(sc, window, start):
                    if _along(sc) > km and morning:
                        self.drive_to(_along(sc))  # forward: part of the day's drive, not a detour
                        self.since += self.detour_min(sc.candidate.detour_km or 0)
                    else:
                        self.since += self.detour_min(sc.candidate.detour_km or 0) + abs(_along(sc) - km) * self.rate
                    start = round_up(max(self.t + self.since, window.earliest), self._step())
                    self._record(sc, label, start, start + window.duration_min, is_meal=True)
                    return
        self._record(None, label, start, start + window.duration_min, is_meal=True)

    def visit_in_city(self, sc: ScoredCandidate, meals: list[ScoredCandidate]) -> bool:
        """A sight in the starting city or the destination, reached by city travel from where we are."""
        assert self.here is not None
        duration = visit_minutes(sc, self.cfg)
        self.meals_due_in_city(meals, self.t + travel_minutes(self.here, sc.place.location, self.cfg) + duration)
        travel = travel_minutes(self.here, sc.place.location, self.cfg)
        arrive = round_up(self.t + self.since + travel, self._step())
        start = earliest_open(sc, self.day, arrive, duration, self.ctx.sleep, self.cfg.schedule.open_check_step_min)
        if start is None or start - arrive > self.cfg.schedule.max_wait_min:
            return False
        self.since = start - self.t
        self._record(sc, "", start, start + duration, is_meal=False)
        self.here = sc.place.location
        return True

    def meals_due_in_city(self, pool: list[ScoredCandidate], until: float) -> None:
        for label, window in self.ctx.meal_windows()[1:]:
            if label in self.eaten or self.here is None:
                continue
            if self.t <= window.latest and until >= window.earliest:
                self.eat_in_city(label, window, pool, self.here)


def _choose_stops(pool: list[ScoredCandidate], lo: float, hi: float, minutes: float, every_min: int,
                  taken: set[int], min_score: float = 0.0) -> list[_Stop]:
    """At most one stop per window of every_min minutes of driving: the best place in each window scoring
    at least min_score. Stops are spaced along the road instead of bunched in whichever town has the most
    to do, and a stretch with nothing good is driven straight through."""
    windows = round(minutes / every_min) if every_min > 0 else 0
    if windows <= 0 or hi <= lo:
        return []
    width = (hi - lo) / windows
    stops: list[_Stop] = []
    for k in range(windows):
        a, b = lo + k * width, lo + (k + 1) * width
        inside = [sc for sc in pool if id(sc) not in taken and sc.score >= min_score and a <= _along(sc) < b]
        if inside:
            best = max(inside, key=lambda sc: (sc.score, -(sc.candidate.detour_km or 0), -sc.rank))
            taken.add(id(best))
            stops.append(_Stop(best, _along(best), best.candidate.detour_km or 0))
    return stops


def _eta(stops: list[_Stop], depart: float, lo: float, rate: float, clock: _RouteDay) -> Callable[[float], float]:
    """Estimated time of reaching road km `km`, given the stops before it."""
    ordered = sorted(stops, key=lambda s: s.along_km)

    def eta(km: float) -> float:
        t, pos = depart, lo
        for stop in ordered:
            if stop.along_km > km:
                break
            t += (stop.along_km - pos) * rate + 2 * clock.detour_min(stop.off_km)
            t += stop.meal[1].duration_min if stop.meal else clock.visit_min(stop.sc)
            pos = stop.along_km
        return t + (km - pos) * rate

    return eta


MUST_VISIT_MEAL_BONUS = 100.0


def _pick_road_meal(
    label: str, window: MealWindow, road_meals: list[ScoredCandidate], lo: float, hi: float,
    eta: Callable[[float], float], clock: _RouteDay,
) -> Optional[_Stop]:
    """Balance quality and timing: each open spot on today's road is worth its score minus
    meal_timing_penalty_per_hour for every hour from the middle of the window it would be eaten, and must
    fall within meal_flex_min of the window."""
    rt = clock.cfg.road_trip
    ideal = (window.earliest + window.latest) / 2
    best: Optional[tuple[float, ScoredCandidate]] = None
    for sc in road_meals:
        if not lo <= _along(sc) <= hi:
            continue
        start = max(eta(_along(sc)) + clock.detour_min(sc.candidate.detour_km or 0), window.earliest - rt.meal_flex_min)
        if start > window.latest + rt.meal_flex_min or not clock.meal_ok(sc, window, start):
            continue
        value = sc.score - rt.meal_timing_penalty_per_hour * abs(start - ideal) / 60
        if sc.candidate.must_visit:
            value += MUST_VISIT_MEAL_BONUS  # a must-visit restaurant on today's road wins its meal
        if best is None or value > best[0]:
            best = (value, sc)
    if best is None:
        return None
    sc = best[1]
    return _Stop(sc, _along(sc), sc.candidate.detour_km or 0, meal=(label, window))


@dataclass
class _Ends:
    """How a driving day starts and ends: in a city (location, pool name, sights to see there), in an
    overnight town on the road, or neither."""

    start_city: Optional[tuple[LatLng, str, int]] = None
    end_city: Optional[tuple[LatLng, str, int]] = None
    overnight: Optional[Overnight] = None
    must_visit_at_start: bool = False  # day 1: see the starting city's must-visits before setting off
    must_visit_on_arrival: bool = False  # the end city has no days of its own: see its must-visits on arrival


def _drive_day(day: date, lo: float, hi: float, rate: float, stops: list[_Stop], pools: Pools, ends: _Ends,
               ctx: PlanContext, short: bool = False) -> _RouteDay:
    cfg = ctx.config
    road_meals = pools.meals("route")
    clock = _RouteDay(day, lo, hi, rate, ctx, short)
    breakfast = cfg.meals.breakfast

    # Morning: breakfast where we woke up, and on day 1 something to do before setting off.
    if ends.start_city is not None:
        where, name, sights = ends.start_city
        clock.here = where
        clock.eat_in_city("Breakfast", breakfast, pools.meals(name), where)
        open_ = [sc for sc in pools.activities(name) if sc.status != "scheduled"]
        must = [sc for sc in open_ if sc.candidate.must_visit] if ends.must_visit_at_start else []
        for sc in must:
            clock.visit_in_city(sc, pools.meals(name))
        options = [sc for sc in open_ if not sc.candidate.must_visit][:cfg.road_trip.origin_activity_options]
        seen = 0
        for sc in options:
            if seen >= sights:
                break
            seen += clock.visit_in_city(sc, pools.meals(name))
        clock.meals_due_in_city(pools.meals(name), clock.t)
        if clock.here is not None:
            clock.since += travel_minutes(clock.here, where, cfg)  # back to where the road starts
        clock.here = None
    else:
        clock.eat_in_town("Breakfast", breakfast, road_meals, lo, morning=True)

    # The drive: sights and meal stops in road order.
    planned: set[str] = set()
    eta = _eta(stops, clock.t + clock.since, lo, rate, clock)
    lunch = _pick_road_meal("Lunch", cfg.meals.lunch, road_meals, lo, hi, eta, clock)
    route_stops = list(stops) + ([lunch] if lunch else [])
    if lunch:
        planned.add("Lunch")
    eta = _eta(route_stops, clock.t + clock.since, lo, rate, clock)
    dinner_window = cfg.meals.dinner
    arrives_for_dinner = eta(hi) <= dinner_window.latest
    if not (arrives_for_dinner and (ends.end_city is not None or ends.overnight is not None)):
        dinner = _pick_road_meal("Dinner", dinner_window, road_meals, lo, hi, eta, clock)
        if dinner:
            route_stops.append(dinner)
            planned.add("Dinner")
    for stop in sorted(route_stops, key=lambda s: (s.along_km, s.meal is None)):
        clock.visit(stop, planned)
    clock.drive_to(hi)

    # Evening: sights and dinner at the destination, or dinner in the overnight town.
    if ends.end_city is not None:
        where, name, sights = ends.end_city
        clock.here = where
        open_ = [sc for sc in pools.activities(name) if sc.status != "scheduled"]
        # Must-visits there are seen on arrival, unless the trip stays there (plan_stay has them then).
        must = [sc for sc in open_ if sc.candidate.must_visit] if ends.must_visit_on_arrival else []
        for sc in must:
            clock.visit_in_city(sc, pools.meals(name))
        seen = 0
        for sc in [sc for sc in open_ if not sc.candidate.must_visit][:max(sights * 4, sights)]:
            if seen >= sights:  # sights is how many to see; a closed place or a late opener doesn't cost one
                break
            seen += clock.visit_in_city(sc, pools.meals(name))
        clock.meals_due_in_city(pools.meals(name), ctx.sleep)
    elif "Dinner" not in clock.eaten and clock.t <= dinner_window.latest + cfg.road_trip.meal_flex_min:
        clock.eat_in_town("Dinner", dinner_window, road_meals, hi)
    clock.overdue_meals(ctx.sleep)
    return clock


def _fit_day(day: date, lo: float, hi: float, rate: float, stops: list[_Stop], pools: Pools, ends: _Ends,
             ctx: PlanContext) -> _RouteDay:
    """Plans the day, dropping its weakest optional stop until it ends by bedtime with all three meals and every
    forced stop (a must-visit, or the best place of a stopping spot passed without days) made it in: a long
    drive comes before the side stops. Then once more with every stop a quick one (short_stop_min), and the plan
    that keeps more stops wins: a long driving day still has its highlight, and a few others, seen briefly,
    rather than none at all."""

    def fitted(short: bool) -> _RouteDay:
        kept = list(stops)
        while True:
            clock = _drive_day(day, lo, hi, rate, kept, pools, ends, ctx, short)
            optional = [s for s in kept if not s.forced]
            placed = {id(sc) for sc in clock.placed}
            forced_in = all(id(s.sc) in placed for s in kept if s.forced)
            meals_done = {"Breakfast", "Lunch", "Dinner"} <= clock.eaten
            if (clock.t <= ctx.sleep and forced_in and meals_done) or not optional:
                return clock
            kept.remove(min(optional, key=lambda s: (s.sc.score, -s.sc.rank)))

    def road_stops(clock: _RouteDay) -> int:
        on_road = {id(s.sc) for s in stops}
        return sum(1 for sc in clock.placed if id(sc) in on_road)

    full = fitted(False)
    if road_stops(full) == len(stops):
        return full  # every stop fits at its usual length
    quick = fitted(True)
    return quick if road_stops(quick) > road_stops(full) else full


def plan_road_trip(
    pool: SearchPool, order: list[int], spots: list[int], destination: Optional[int], dates: list[date],
    pools: Pools, ctx: PlanContext, warnings: list[str],
) -> tuple[list[Day], list[LegOut], dict[int, int], dict[int, float]]:
    """(days, legs, days at each stop, each stop's attractiveness)."""
    cfg = ctx.config
    rt = cfg.road_trip
    stops, legs = pool.stops, pool.legs

    def pool_name(stop: int) -> str:
        return "start" if stop == 0 else "end" if stop == destination else f"stop:{stop}"

    attractiveness: dict[int, float] = {}
    for s in spots:
        attractiveness[s] = round(sum(sc.score for sc in pools.activities(pool_name(s))[:rt.attractiveness_top_k]), 3)
    if destination is not None:
        dest_score = sum(sc.score for sc in pools.activities("end")[:rt.attractiveness_top_k])
        max_spot_attr = max((attractiveness[s] for s in spots), default=10.0)
        attractiveness[destination] = round(max(dest_score, max_spot_attr * 1.5, 10.0), 3)

    user_stops = pool.user_stops if pool.user_stops is not None else ctx.user_stop_count
    chosen_stops = {k for k in range(len(stops)) if user_stops is None or k < user_stops}
    stays, stretches = allocate_days(len(dates), order, legs, spots, destination, attractiveness, ctx, chosen_stops)
    every = rt.stop_every_min[ctx.stop_frequency]
    lodging = [ScoredCandidate(c, 0.0, {}, []) for c in pool.candidates  # hotels along the road, for overnights
               if c.category == "lodging" and c.segment == "route"]
    km = [0.0]
    for leg in legs:
        km.append(km[-1] + leg.distance_km)

    # Stops the trip had no day for but the traveler can reach in a short drive: sights, then the night there.
    quick = {order[st.to_pos] for st in stretches if st.to_pos < len(order) - 1 and stays.get(order[st.to_pos], 0) == 0
             and order[st.to_pos] in (spots if destination is None else [*spots, destination])
             and (user_stops is None or order[st.to_pos] < user_stops)}
    for stop in sorted(quick):
        warnings.append(f"There aren't enough days for a full day at {stops[stop].name}, so it's a same-day visit: "
                        "a short drive there, a few sights, and a night before moving on. Add days to stay longer.")
    remaining = list(dates)
    days: list[Day] = []
    drive_spans: list[tuple[float, float]] = []
    must_route = [sc for sc in pools.activities("route") if sc.candidate.must_visit]
    must_road_meals = [sc for sc in pools.meals("route") if sc.candidate.must_visit]
    taken: set[int] = {id(sc) for sc in must_route}  # forced onto their own day below, never chosen as extras

    def take(count: int) -> list[date]:
        chunk, remaining[:] = remaining[:count], remaining[count:]
        return chunk

    for k, stretch in enumerate(stretches):
        from_stop, to_stop = order[stretch.from_pos], order[stretch.to_pos]
        passing = [(order[p], km[p]) for p in range(stretch.from_pos + 1, stretch.to_pos)]
        rate = stretch.minutes / max(stretch.km_to - stretch.km_from, 1e-6)
        nights = place_overnights(stretch, lodging, pools.meals("route"), ctx, must_route)
        bounds = [stretch.km_from] + [n.km for n in nights] + [stretch.km_to]
        final = k == len(stretches) - 1
        for j, d in enumerate(take(stretch.days)):
            lo, hi = bounds[j], bounds[j + 1]
            last = j == stretch.days - 1
            quick_arrival = last and to_stop in quick
            road = [] if quick_arrival else _choose_stops(
                pools.activities("route"), lo, hi, (hi - lo) * rate, every, taken, rt.min_stop_score)
            chosen = list(road)
            for spot, at_km in passing:  # a stopping spot with no days of its own: still see its best place
                if lo <= at_km < hi or (last and at_km >= hi):
                    there = [sc for sc in pools.activities(pool_name(spot)) if id(sc) not in taken]
                    for sc in [sc for sc in there if sc.candidate.must_visit] or there[:1]:  # and all its must-visits
                        taken.add(id(sc))
                        chosen.append(_Stop(sc, at_km, geo.haversine_km(sc.place.location, stops[spot].location),
                                            forced=True))

            def in_day(sc: ScoredCandidate) -> bool:
                return lo <= _along(sc) < hi or (final and last and _along(sc) >= hi)

            chosen += [_Stop(sc, _along(sc), sc.candidate.detour_km or 0, forced=True) for sc in must_route if in_day(sc)]

            arrival_sights = rt.destination_activities if final and to_stop == destination and not stays.get(
                destination) else 0
            if quick_arrival:
                arrival_sights = rt.quick_stop_activities
            ends = _Ends(
                start_city=(stops[from_stop].location, pool_name(from_stop),
                            rt.origin_activities if k == 0 else 0) if j == 0 else None,
                end_city=(stops[to_stop].location, pool_name(to_stop), arrival_sights) if last else None,
                overnight=None if last else nights[j],
                must_visit_at_start=k == 0 and j == 0,
                must_visit_on_arrival=last and not stays.get(to_stop),
            )
            clock = _fit_day(d, lo, hi, rate, chosen, pools, ends, ctx)
            # More windows pick more stops than a day may hold, and trimming the weakest until it fits can leave fewer
            # than wider windows would have: the stop frequency is a most, so the day takes whichever spacing (this
            # one or a sparser one) gets the most roadside stops in.
            if road:
                def placed_road(c: _RouteDay, picks: list[_Stop]) -> int:
                    ids = {id(sc) for sc in c.placed}
                    return sum(id(s.sc) in ids for s in picks)

                best = placed_road(clock, road)
                for wider in sorted(v for v in set(rt.stop_every_min.values()) if v > every):
                    others = taken - {id(s.sc) for s in road}
                    alt_taken = set(others)
                    alt_road = _choose_stops(pools.activities("route"), lo, hi, (hi - lo) * rate, wider, alt_taken,
                                             rt.min_stop_score)
                    alt_chosen = alt_road + [s for s in chosen if s not in road]
                    alt_clock = _fit_day(d, lo, hi, rate, alt_chosen, pools, ends, ctx)
                    if placed_road(alt_clock, alt_road) > best:
                        best, clock, chosen = placed_road(alt_clock, alt_road), alt_clock, alt_chosen
                        taken.clear()
                        taken.update(alt_taken)
                        road = alt_road
            # A must-visit restaurant on today's road that didn't make lunch or dinner is still a stop.
            missed = [sc for sc in must_road_meals if in_day(sc) and sc.place.id not in clock.used_meals
                      and sc.place.id not in ctx.used_meals]
            if missed:
                chosen += [_Stop(sc, _along(sc), sc.candidate.detour_km or 0, forced=True) for sc in missed]
                clock = _fit_day(d, lo, hi, rate, chosen, pools, ends, ctx)
            if clock.t > ctx.sleep and any(s.sc.candidate.must_visit for s in chosen):
                warnings.append(f"Your must-visit stops make {d.strftime('%A, %B')} {d.day} a long day: it runs past "
                                f"{ctx.sleep // 60:02d}:{ctx.sleep % 60:02d}.")

            ctx.used_meals |= clock.used_meals
            for sc in clock.placed:
                sc.status = "scheduled"
                sc.scheduled_date = d.isoformat()
            taken -= {id(s.sc) for s in chosen} - {id(sc) for sc in clock.placed}  # unused stops stay available
            drive_spans.append((lo, hi))
            days.append(Day(
                date=d, day_index=len(days), kind="transit", stop_index=to_stop if last else None,
                stop_name=f"{stops[from_stop].name} → {stops[to_stop].name}", drive_minutes=int(round((hi - lo) * rate)),
                activities=clock.activities, route_from_km=round(lo, 1), route_to_km=round(hi, 1),
                overnight=None if last else nights[j].name,
                overnight_location=None if last or nights[j].location is None
                else LatLngOut(lat=nights[j].location.lat, lng=nights[j].location.lng),
            ))

        if to_stop in spots and stays.get(to_stop, 0) > 0:
            spot_bubbles = [b for b in pool.bubbles if b.stop_index == to_stop]
            days += plan_stay(take(stays[to_stop]), stops[to_stop], spot_bubbles, pools.activities(pool_name(to_stop)),
                              pools.meals(pool_name(to_stop)), ctx, len(days))

    if destination is not None and stays.get(destination, 0) > 0:
        dest_bubbles = [b for b in pool.bubbles if b.stop_index == destination]
        days += plan_stay(take(stays[destination]), stops[destination], dest_bubbles, pools.activities("end"),
                          pools.meals("end"), ctx, len(days))

    if order and len(order) > 2 and order[0] == order[-1]:
        total_drive_hours = sum(leg.duration_min for leg in legs) / 60.0
        total_days = len(dates)
        avg_drive_daily = total_drive_hours / max(1, total_days)
        unvisited_spots = [s for s in spots if stays.get(s, 0) == 0]
        if avg_drive_daily >= 4.0 or (unvisited_spots and avg_drive_daily >= 2.5):
            warnings.append(
                f"Round-trip timing notice: The round trip covers approximately {round(sum(l.distance_km for l in legs), 1):,.0f} km "
                f"and {round(total_drive_hours, 1)} hours of driving across {total_days} days "
                f"(averaging {round(avg_drive_daily, 1)} hours/day). "
                f"Time for activities and sightseeing at your stops is limited; consider adding more days for a more relaxed itinerary."
            )

    legs_out = []
    for i, leg in enumerate(legs):
        on_leg = sum(1 for lo, hi in drive_spans if km[i] <= (lo + hi) / 2 < km[i + 1])
        legs_out.append(LegOut(index=i, from_stop=order[i], to_stop=order[i + 1], distance_km=round(leg.distance_km, 1),
                               duration_min=round(leg.duration_min, 1), transit_days=on_leg))
    return days, legs_out, {s: stays.get(s, 0) for s in range(len(stops))}, attractiveness
