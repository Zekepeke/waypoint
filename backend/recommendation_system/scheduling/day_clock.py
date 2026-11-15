"""Walks one day forward place by place, slotting breakfast, lunch and dinner in as their windows come up.

A day with pinned items (events at a fixed time, PlanContext.fixed_blocks) is walked around them: nothing is planned
over one, and nothing so close before it that there's no time to get to its venue. When the next thing doesn't fit
before an item, the clock goes to the venue for it and carries on from there when it ends; a meal that can't go
before it moves after it if that's still within the meal's window, else earlier, up to EARLY_MEAL_MIN before its
window opens (dinner at 17:00 before a 19:30 show), and is skipped only when neither fits. Its venue isn't also
planned as a visit or a meal that day. A day without any is walked exactly as before."""

from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import MealWindow
from recommendation_system.domain import LatLng, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.pinned import EARLY_MEAL_MIN, END_OF_DAY, FixedBlock, is_venue, pinned_activity
from recommendation_system.scheduling.timing import (
    earliest_open,
    sunday_weekday,
    placeholder_meal,
    round_up,
    to_activity,
    travel_minutes,
    visit_minutes,
)
from recommendation_system.schemas import Activity




class DayClock:
    def __init__(
        self, day: date, ctx: PlanContext, meal_pool: Optional[list[ScoredCandidate]],
        pinned_meals: Optional[list[ScoredCandidate]] = None,
    ) -> None:
        self.day = day
        self.t = ctx.wake
        self.location: Optional[LatLng] = None
        self.ctx = ctx
        self.meal_pool = meal_pool  # None = feasibility check / on the road: placeholder meals
        self.pinned_meals = pinned_meals or []  # must-visit restaurants/cafes: eaten at the first meal they're open for
        self.pending = list(ctx.meal_windows())
        self.activities: list[Activity] = []
        self.has_stop = False
        self.blocks: list[FixedBlock] = list(ctx.fixed_blocks.get(day, ()))  # still ahead today, in time order
        self.venues: tuple[FixedBlock, ...] = tuple(self.blocks)

    # -- pinned items --

    def _at_venue(self, sc: ScoredCandidate) -> bool:
        """Whether sc is one of today's pinned venues (planned as the pinned stop, never as a visit or meal too)."""
        return any(is_venue(sc.place.id, sc.place.name, sc.place.location, b) for b in self.venues)

    def _leaves_time_for_next_block(self, end: int, there: Optional[LatLng]) -> bool:
        if not self.blocks:
            return True
        block = self.blocks[0]
        travel = travel_minutes(there, block.location, self.ctx.config) if there is not None else 0
        return end + travel <= block.start

    def _attend_next_block(self) -> None:
        """Go to the next pinned item's venue for it: its stop, at its time; the clock carries on when it ends."""
        block = self.blocks.pop(0)
        travel = travel_minutes(self.location, block.location, self.ctx.config) if self.location is not None else 0
        self.activities.append(pinned_activity(block).model_copy(update={"travel_minutes_from_previous": travel}))
        self.t = max(self.t, min(block.end, END_OF_DAY))
        self.location = block.location
        self.has_stop = True

    def _fits_after_a_block(self, sc: ScoredCandidate, duration: int, latest_end: int, max_wait: Optional[int]) -> bool:
        """Whether sc could be visited after one of the pinned items still ahead (before the one after it)."""
        cfg = self.ctx.config
        t = self.t
        for i, block in enumerate(self.blocks):
            t = max(t, min(block.end, END_OF_DAY))
            nxt = self.blocks[i + 1] if i + 1 < len(self.blocks) else None
            arrive = round_up(t + cfg.day.buffer_min + travel_minutes(block.location, sc.place.location, cfg),
                              cfg.travel.round_to_min)
            limit = latest_end if nxt is None else min(
                latest_end, nxt.start - travel_minutes(sc.place.location, nxt.location, cfg))
            start = earliest_open(sc, self.day, arrive, duration, limit, cfg.schedule.open_check_step_min)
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
        self.ctx.used_meals.add(spot.place.id)
        spot.status = "scheduled"
        spot.scheduled_date = self.day.isoformat()
        self.activities.append(to_activity(spot, start, start + window.duration_min, travel, is_meal=True))
        self.location = spot.place.location
        self.t = start + window.duration_min

    def _eat_around_next_block(self, label: str, window: MealWindow, early: bool) -> None:
        """The meal doesn't fit before the next pinned item in its window: after the item if that's still in the
        window (picked near the venue then), else before it starting up to EARLY_MEAL_MIN earlier than the window,
        else it's skipped."""
        if min(self.blocks[0].end, END_OF_DAY) <= window.latest:
            self._attend_next_block()
            self.eat(label, window, early)
        elif not early:
            self.eat(label, self._earlier(window), early=True)

    @staticmethod
    def _earlier(window: MealWindow) -> MealWindow:
        return window.model_copy(update={"earliest": max(0, window.earliest - EARLY_MEAL_MIN)})

    def _due_before_next_block(self, window: MealWindow, upcoming_end: int) -> bool:
        """Whether the meal has to be eaten now, early, to fit before the next pinned item: the item leaves no room for
        it after (it ends past the window) nor in the window before it, the clock has reached the earlier start the
        meal may take, and the next activity would run into the time the meal needs before the item."""
        if not self.blocks:
            return False
        block = self.blocks[0]
        must_go_before = min(block.end, END_OF_DAY) > window.latest
        no_room_in_window = window.earliest + window.duration_min > block.start
        return (must_go_before and no_room_in_window and self.t >= window.earliest - EARLY_MEAL_MIN
                and upcoming_end > block.start - window.duration_min)

    def _meal_room_before_next_block(self, there: LatLng) -> Optional[int]:
        """The latest a visit at `there` may end so the next meal still fits early before the next pinned item, or
        None when no meal needs the room: one that can't go after the item nor in its window before it, but fits from
        up to EARLY_MEAL_MIN earlier. Without it, a visit that starts before the meal is due could take the time it
        needs. The meal spot isn't picked yet, so getting to it and from it to the venue is taken as twice the way
        from the visit to the venue."""
        if not self.blocks or not self.pending:
            return None
        block = self.blocks[0]
        _, window = self.pending[0]
        must_go_before = min(block.end, END_OF_DAY) > window.latest
        no_room_in_window = window.earliest + window.duration_min > block.start
        fits_early = window.earliest - EARLY_MEAL_MIN + window.duration_min <= block.start
        if must_go_before and no_room_in_window and fits_early:
            return block.start - window.duration_min - 2 * travel_minutes(there, block.location, self.ctx.config)
        return None

    def start_day(self, near: Optional[LatLng]) -> None:
        """Breakfast first, picked near where the day's activities are."""
        self.location = near
        if self.pending:
            label, window = self.pending.pop(0)
            self.eat(label, window)

    def meals_due(self, upcoming_end: int) -> None:
        """Eat any meal whose window has opened, or that the next activity would push past its window."""
        while self.pending:
            label, window = self.pending[0]
            if self.t > window.latest:
                self.pending.pop(0)  # missed it
                continue
            if self.t >= window.earliest or upcoming_end > window.latest or (
                    self.blocks and self._due_before_next_block(window, upcoming_end)):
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
                latest_end, block.start - travel_minutes(sc.place.location, block.location, cfg))
            meal_room = self._meal_room_before_next_block(sc.place.location)
            if meal_room is not None:
                limit = min(limit, meal_room)
            start = earliest_open(sc, self.day, arrive, duration, limit, cfg.schedule.open_check_step_min)
            if start is not None and (max_wait is None or start - arrive <= max_wait):
                break
            if block is None or not self._fits_after_a_block(sc, duration, latest_end, max_wait):
                return None
            if meal_room is not None:  # the meal goes before the item, so before going on to it
                label, window = self.pending.pop(0)
                self.eat(label, window)
                continue
            self._attend_next_block()
        self.activities.append(to_activity(sc, start, start + duration, travel))
        self.t = start + duration
        self.location = sc.place.location
        self.has_stop = True
        return start
