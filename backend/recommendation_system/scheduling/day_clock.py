"""Walks one day forward place by place, slotting breakfast, lunch and dinner in as their windows come up.

A day with pinned items (events at a fixed time, PlanContext.fixed_blocks) is walked around them: nothing is planned
over one, and nothing so close before it that there's no time to get to its venue. When the next thing doesn't fit
before an item, the clock goes to the venue for it and carries on from there when it ends. A meal that can't go
before it in its window moves after it if that's still within the window, else earlier: as late as still makes the
item with PRE_EVENT_ARRIVAL_MIN to spare, and no earlier than EARLY_MEAL_MIN before the window opens (dinner
17:45-19:00 before a 19:30 show 10 minutes away), skipped
only when even that doesn't fit. While such a meal is still to come, the time it needs is kept free, and the clock
only moves past the item once nothing else fits before it (retry_around_blocks, shortest visits first). Nothing is
planned after an evening item (one that ends after the last meal could start). No pinned venue is planned as a visit
or a meal (engine.py leaves them out of the trip). A booked flight that clears the day before it lands or after it
leaves (FixedBlock.clears) is walked around as taking that time too (busy_start, busy_end): nothing is planned before
an arriving flight lands, and the day ends in time to get to a departing one. A day without any is walked exactly as
before."""

from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import MealWindow
from recommendation_system.domain import LatLng, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.pinned import (
    EARLY_MEAL_MIN,
    END_OF_DAY,
    PRE_EVENT_ARRIVAL_MIN,
    FixedBlock,
    is_venue,
    pinned_activity,
)
from recommendation_system.scheduling.timing import (
    clock,
    earliest_open,
    sunday_weekday,
    placeholder_meal,
    round_up,
    to_activity,
    travel_minutes,
    visit_minutes,
)
from recommendation_system.scheduling.weather_rules import is_outdoor, needs_daylight, rainy_windows, sunset_minutes
from recommendation_system.schemas import Activity, DayReason, DayReasonCode, DayWeather




class DayClock:
    def __init__(
        self, day: date, ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
        pinned_meals: Optional[list[ScoredCandidate]] = None, weather: Optional[DayWeather] = None,
    ) -> None:
        self.day = day
        self.t = ctx.wake_on(day)  # later on a day the traveler lands
        self.location: Optional[LatLng] = None
        self.ctx = ctx
        self.meal_pool = meal_pool  # None = feasibility check / on the road: placeholder meals
        self.pinned_meals = pinned_meals or []  # must-visit restaurants/cafes: eaten at the first meal they're open for
        # The day's meals, without those already over when it starts (a day that starts at 3 PM has only dinner),
        # and without one a pinned or kept restaurant in its window already is: no second one is planned.
        self.pending = [(label, w) for label, w in ctx.meal_windows()
                        if w.latest >= self.t and not any(b.is_meal_in(w) for b in ctx.fixed_blocks.get(day, ()))]
        self.first_meal = ctx.meal_windows()[0][0]  # breakfast: had first thing, when the day starts in time for it
        self.activities: list[Activity] = []
        self.has_stop = False
        self.blocks: list[FixedBlock] = list(ctx.fixed_blocks.get(day, ()))  # still ahead today, in time order
        self.venues: tuple[FixedBlock, ...] = tuple(self.blocks)
        # The day's weather (weather_rules.py): outdoor places stay out of a forecast's rainy hours, and places that
        # need daylight end before sunset. Without weather, nothing changes.
        self.rain = rainy_windows(weather)
        sunset = sunset_minutes(weather)
        self.sunset = sunset
        self.daylight_end = sunset - ctx.config.weather.daylight_margin_min if sunset is not None else None
        # Why the day came out as it did, noted as the clock decides (schemas/day_reasons.py): what rain or sunset
        # changed, kept from every clock of the date; what was placed anyway, only from its last clock (the plan's).
        self.rule_reasons = ctx.rule_reasons.setdefault(day, [])
        self.placement_reasons: list[DayReason] = []
        ctx.placement_reasons[day] = self.placement_reasons

    def _note(self, reason: DayReason) -> None:
        noted = self.placement_reasons if reason.code == DayReasonCode.MUST_VISIT_IN_RAIN else self.rule_reasons
        if reason not in noted:
            noted.append(reason)

    def _note_weather(self, sc: ScoredCandidate, arrive: int, duration: int, limit: int, weather_limit: int,
                      blocked: list[tuple[int, int]], start: Optional[int]) -> None:
        """When rain or daylight changed when sc could be visited (or whether it could), say so."""
        step = self.ctx.config.schedule.open_check_step_min
        plain = earliest_open(sc, self.day, arrive, duration, limit, step)
        if plain == start:
            return
        if blocked and earliest_open(sc, self.day, arrive, duration, limit, step, blocked) != plain:
            self._note(DayReason(code=DayReasonCode.RAIN_INDOOR_HOURS,
                                 params={"from": clock(self.rain[0][0]), "to": clock(self.rain[-1][1])}))
        if weather_limit < limit and self.sunset is not None and \
                earliest_open(sc, self.day, arrive, duration, weather_limit, step) != plain:
            self._note(DayReason(code=DayReasonCode.SUNSET, params={"time": clock(self.sunset)}))

    # -- weather --

    def _weather_limits(self, sc: ScoredCandidate, limit: int) -> tuple[int, list[tuple[int, int]]]:
        """The latest sc may end given daylight, and the windows it can't overlap (rain). A must-visit is exempt from
        both: the traveler asked for it (an observation deck at night is still worth it), so it's never dropped."""
        cfg = self.ctx.config
        if sc.candidate.must_visit:
            return limit, []
        if self.daylight_end is not None and needs_daylight(sc, cfg):
            limit = min(limit, self.daylight_end)
        blocked = self.rain if self.rain and is_outdoor(sc, cfg) else []
        return limit, blocked

    # -- pinned items --

    def _at_venue(self, sc: ScoredCandidate) -> bool:
        """Whether sc is one of today's pinned venues (planned as the pinned stop, never as a visit or meal too)."""
        return any(is_venue(sc.place.id, sc.place.name, sc.place.location, b) for b in self.venues)

    def _leaves_time_for_next_block(self, end: int, there: Optional[LatLng]) -> bool:
        if not self.blocks:
            return True
        block = self.blocks[0]
        travel = travel_minutes(there, block.location, self.ctx.config) if there is not None else 0
        return end + travel <= block.busy_start

    def _attend_next_block(self) -> None:
        """Go to the next pinned item's venue for it: its stop, at its time; the clock carries on when it ends."""
        block = self.blocks.pop(0)
        travel = travel_minutes(self.location, block.location, self.ctx.config) if self.location is not None else 0
        self.activities.append(pinned_activity(block).model_copy(update={"travel_minutes_from_previous": travel}))
        self.t = max(self.t, min(block.busy_end, END_OF_DAY))
        self.location = block.location
        self.has_stop = True

    def _fits_after_a_block(self, sc: ScoredCandidate, duration: int, latest_end: int, max_wait: Optional[int]) -> bool:
        """Whether sc could be visited after one of the pinned items still ahead (before the one after it)."""
        cfg = self.ctx.config
        t = self.t
        for i, block in enumerate(self.blocks):
            if self._is_evening(block):
                return False
            t = max(t, min(block.busy_end, END_OF_DAY))
            nxt = self.blocks[i + 1] if i + 1 < len(self.blocks) else None
            arrive = round_up(t + cfg.day.buffer_min + travel_minutes(block.location, sc.place.location, cfg),
                              cfg.travel.round_to_min)
            limit = latest_end if nxt is None else min(
                latest_end, nxt.busy_start - travel_minutes(sc.place.location, nxt.location, cfg))
            limit, blocked = self._weather_limits(sc, limit)
            start = earliest_open(sc, self.day, arrive, duration, limit, cfg.schedule.open_check_step_min, blocked)
            if start is not None and (max_wait is None or start - arrive <= max_wait):
                return True
        return False

    def _arrival(self, sc: ScoredCandidate, window: MealWindow) -> int:
        """When the meal there would start: after getting there from here, and no earlier than the window."""
        travel = travel_minutes(self.location, sc.place.location, self.ctx.config) if self.location is not None else 0
        return round_up(max(self.t + travel, window.earliest), self.ctx.config.travel.round_to_min)

    def _open_for_meal(self, sc: ScoredCandidate, window: MealWindow, wday: int) -> bool:
        # Checked at the time the meal would actually start there (travel included), so a spot that closes
        # while the traveler is still walking over isn't picked.
        start = self._arrival(sc, window)
        return sc.place.is_open_for(wday, start, start + window.duration_min)

    def _pick_spot(self, window: MealWindow) -> Optional[ScoredCandidate]:
        """A must-visit pinned to today if it's open, else the best-ranked open spot of the right kind within
        meal_search_km, else the nearest one."""
        wday = sunday_weekday(self.day)
        if self.meal_pool is not None:
            for sc in self.pinned_meals:
                if (sc.category in window.categories and sc.place.id not in self.ctx.used_meals
                        and self._open_for_meal(sc, window, wday) and not (self.venues and self._at_venue(sc))):
                    return sc
        if not self.meal_pool:
            return None
        avoid = set(self.ctx.config.meals.avoid_types)
        options = [
            sc for sc in self.meal_pool
            if sc.category in window.categories and sc.place.id not in self.ctx.used_meals
            and sc.place.primary_type not in avoid and not avoid.intersection(sc.place.types)
            and self._open_for_meal(sc, window, wday)
            and not (self.venues and self._at_venue(sc))
        ]
        if not options or self.location is None:
            return options[0] if options else None
        here = self.location
        if self.ctx.food_excluded:
            # Food & dining excluded: tailor meals to quick locations near adjacent activity (closest distance & low detour)
            quick_types = {"fast_food", "cafe", "bakery", "sandwich", "bistro", "deli", "food_court", "convenience"}
            def distance_and_quickness(sc: ScoredCandidate) -> float:
                d = geo.haversine_km(here, sc.place.location)
                all_types = set([sc.place.primary_type] + list(sc.place.types or []))
                bonus = 0.5 if quick_types.intersection(all_types) else 0.0
                return max(0.0, d - bonus)
            return min(options, key=distance_and_quickness)
        elif self.ctx.food_preferred:
            # Food & dining preferred: more freedom to find top-rated food options further away
            search_radius = self.ctx.config.schedule.meal_search_km * 2.5
            near = [sc for sc in options if geo.haversine_km(here, sc.place.location) <= search_radius]
            return near[0] if near else min(options, key=lambda sc: geo.haversine_km(here, sc.place.location))
        else:
            near = [sc for sc in options if geo.haversine_km(here, sc.place.location) <= self.ctx.config.schedule.meal_search_km]
            return near[0] if near else min(options, key=lambda sc: geo.haversine_km(here, sc.place.location))

    def eat(self, label: str, window: MealWindow, early: bool = False) -> None:
        """`early`: the window was already moved earlier for a pinned item (no further fallback but skipping)."""
        step = self.ctx.config.travel.round_to_min
        start = round_up(max(self.t, window.earliest), step)
        spot = self._pick_spot(window)
        if spot is None:
            if self.blocks and not self._leaves_time_for_next_block(start + window.duration_min, self.location):
                self._eat_around_next_block(label, window, early)
                return
            self.activities.append(placeholder_meal(label, start, start + window.duration_min))
            self.t = start + window.duration_min
            return
        travel = 0
        if self.location is not None:
            travel = travel_minutes(self.location, spot.place.location, self.ctx.config)
            start = round_up(max(self.t + travel, window.earliest), step)
        if self.blocks and not self._leaves_time_for_next_block(start + window.duration_min, spot.place.location):
            self._eat_around_next_block(label, window, early)
            return
        self._have_meal(spot, start, window.duration_min, travel)

    def _have_meal(self, spot: ScoredCandidate, start: int, duration: int, travel: int) -> None:
        self.ctx.used_meals.add(spot.place.id)
        spot.status = "scheduled"
        spot.scheduled_date = self.day.isoformat()
        self.activities.append(to_activity(spot, start, start + duration, travel, is_meal=True))
        self.location = spot.place.location
        self.t = start + duration

    def _eat_around_next_block(self, label: str, window: MealWindow, early: bool) -> None:
        """The meal doesn't fit before the next pinned item in its window: after the item if that's still in the
        window (picked near the venue then), else early before it, else it's skipped."""
        if min(self.blocks[0].busy_end, END_OF_DAY) <= window.latest:
            self._attend_next_block()
            self.eat(label, window, early)
        elif not early:
            self._eat_early(label, window)

    def _eat_early(self, label: str, window: MealWindow) -> None:
        """The meal before the next pinned item, before its window opens: as late as still gets the traveler to the
        venue PRE_EVENT_ARRIVAL_MIN before it starts (dinner 17:45-19:00 before a 19:30 show 10 minutes away), and no
        earlier than EARLY_MEAL_MIN before the window. When that leaves less to spare, it's at the earliest; skipped
        only when it doesn't make the item at all."""
        cfg = self.ctx.config
        step = cfg.travel.round_to_min
        block = self.blocks[0]
        lo = max(0, window.earliest - EARLY_MEAL_MIN)

        def latest_start(there: Optional[LatLng]) -> int:
            to_venue = travel_minutes(there, block.location, cfg) if there is not None else 0
            return (block.busy_start - PRE_EVENT_ARRIVAL_MIN - to_venue - window.duration_min) // step * step

        # Picked for (and checked open at) about when it will be eaten, which getting there may still push later.
        spot = self._pick_spot(window.model_copy(update={"earliest": max(lo, latest_start(self.location))}))
        there = spot.place.location if spot is not None else self.location
        travel = travel_minutes(self.location, there, cfg) if spot is not None and self.location is not None else 0
        arrive = round_up(self.t + travel, step)
        start = max(arrive, lo, latest_start(there))
        if spot is not None and not spot.place.is_open_for(sunday_weekday(self.day), start, start + window.duration_min):
            start = self._arrival(spot, window.model_copy(update={"earliest": max(lo, latest_start(self.location))}))
        if not self._leaves_time_for_next_block(start + window.duration_min, there):
            return  # no time for it before the item: skipped (a warning says so)
        if spot is None:
            self.activities.append(placeholder_meal(label, start, start + window.duration_min))
            self.t = start + window.duration_min
            return
        self._have_meal(spot, start, window.duration_min, travel)

    def _is_evening(self, block: FixedBlock) -> bool:
        """An item that ends after the day's last meal could start: nothing else is planned after it (a park at 22:00
        after a show isn't a visit); what didn't fit before it goes to another day."""
        return min(block.busy_end, END_OF_DAY) > max(w.latest for _, w in self.ctx.meal_windows())

    def retry_around_blocks(self, deferred: list[ScoredCandidate], latest_end: int) -> list[ScoredCandidate]:
        """What didn't fit on the first pass of a day with pinned items, tried again shortest first (so a quick visit
        takes the time before an item instead of a long one being pushed past it); each time nothing more fits
        before the next item, the clock goes past it (go_past_next_block) and what's left is tried after it. Returns
        what still doesn't fit."""
        cfg = self.ctx.config
        remaining = sorted(deferred, key=lambda sc: visit_minutes(sc, cfg))
        while True:
            remaining = [sc for sc in remaining if self.try_visit(sc, latest_end, None) is None]
            if not remaining or not self.go_past_next_block():
                return remaining

    def go_past_next_block(self) -> bool:
        """Nothing more fits before the next pinned item: have the meals that have to go before it, then go to it, so
        what's left can be tried after it. False when there's no item ahead, or it's an evening one."""
        if not self.blocks or self._is_evening(self.blocks[0]):
            return False
        block = self.blocks[0]
        while self.pending:
            label, window = self.pending[0]
            if (window.earliest - EARLY_MEAL_MIN >= block.busy_start
                    or min(block.busy_end, END_OF_DAY) <= window.latest):
                break  # it can still be had after the item
            self.pending.pop(0)
            if self.t <= window.latest:
                self.eat(label, window)
        self._attend_next_block()
        return True

    def _meal_room_before_next_block(self, there: LatLng) -> Optional[int]:
        """The latest a visit at `there` may end so the next meal still fits early before the next pinned item, or
        None when no meal needs the room: one that can't go after the item nor in its window before it, but fits from
        up to EARLY_MEAL_MIN earlier. Without it, a visit that starts before the meal is due could take the time it
        needs, and the PRE_EVENT_ARRIVAL_MIN after it. The meal spot isn't picked yet, so getting to it and from it to
        the venue is taken as twice the way from the visit to the venue."""
        if not self.blocks or not self.pending:
            return None
        block = self.blocks[0]
        _, window = self.pending[0]
        must_go_before = min(block.busy_end, END_OF_DAY) > window.latest
        no_room_in_window = window.earliest + window.duration_min > block.busy_start
        fits_early = window.earliest - EARLY_MEAL_MIN + window.duration_min <= block.busy_start
        if must_go_before and no_room_in_window and fits_early:
            return (block.busy_start - PRE_EVENT_ARRIVAL_MIN - window.duration_min
                    - 2 * travel_minutes(there, block.location, self.ctx.config))
        return None

    def start_day(self, near: Optional[LatLng]) -> None:
        """Breakfast first, picked near where the day's activities are (a day that starts after it has its next meal
        when it's due, not first thing)."""
        self.location = near
        if self.pending and self.pending[0][0] == self.first_meal:
            label, window = self.pending.pop(0)
            self.eat(label, window)

    def meals_due(self, upcoming_end: int) -> None:
        """Eat any meal whose window has opened, or that the next activity would push past its window."""
        while self.pending:
            label, window = self.pending[0]
            if self.t > window.latest:
                self.pending.pop(0)  # missed it
                continue
            if self.t >= window.earliest or upcoming_end > window.latest:
                self.pending.pop(0)
                self.eat(label, window)
                continue
            break

    def finish_meals(self) -> None:
        """The day's last meals, then the pinned items still ahead (the day always has every one of its own)."""
        for label, window in self.pending:
            if self.t <= window.latest:
                self.eat(label, window)
        self.pending = []
        while self.blocks:
            self._attend_next_block()

    def try_visit(self, sc: ScoredCandidate, latest_end: int, max_wait: Optional[int]) -> Optional[int]:
        """Place sc if it fits; returns its start minute, or None (only a meal that came due is kept, and a pinned
        item the clock went to so sc could fit after it). With pinned items ahead, sc goes before the next one if it
        ends in time to get to its venue, else after it (or a later one) when it fits there."""
        cfg = self.ctx.config
        duration = visit_minutes(sc, cfg)
        if self.venues and self._at_venue(sc):
            return None  # the pinned item's own venue: its stop is the visit
        while True:
            buffer = cfg.day.buffer_min if self.has_stop else 0
            travel = travel_minutes(self.location, sc.place.location, cfg) if self.location else 0
            self.meals_due(self.t + buffer + travel + duration)
            if self.location is not None:
                travel = travel_minutes(self.location, sc.place.location, cfg)  # a meal may have moved us
            arrive = round_up(self.t + buffer + travel, cfg.travel.round_to_min)
            block = self.blocks[0] if self.blocks else None
            limit = latest_end if block is None else min(
                latest_end, block.busy_start - travel_minutes(sc.place.location, block.location, cfg))
            meal_room = self._meal_room_before_next_block(sc.place.location)
            if meal_room is not None:
                limit = min(limit, meal_room)
            weather_limit, blocked = self._weather_limits(sc, limit)
            start = earliest_open(sc, self.day, arrive, duration, weather_limit, cfg.schedule.open_check_step_min,
                                  blocked)
            if blocked or weather_limit < limit:
                self._note_weather(sc, arrive, duration, limit, weather_limit, blocked, start)
            if start is not None and (max_wait is None or start - arrive <= max_wait):
                break
            # A meal still to be had before the item keeps the clock before it: something else may fit there yet
            # (go_past_next_block moves on once nothing does).
            if block is None or meal_room is not None or not self._fits_after_a_block(
                    sc, duration, latest_end, max_wait):
                return None
            self._attend_next_block()
        if sc.candidate.must_visit and self.rain and is_outdoor(sc, cfg) and any(
                start < end and begin < start + duration for begin, end in self.rain):
            self._note(DayReason(code=DayReasonCode.MUST_VISIT_IN_RAIN, params={"place": sc.place.name}))
        self.activities.append(to_activity(sc, start, start + duration, travel))
        self.t = start + duration
        self.location = sc.place.location
        self.has_stop = True
        return start
