"""Walks one day forward place by place, slotting breakfast, lunch and dinner in as their windows come up."""

from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system import geo
from recommendation_system.config import MealWindow
from recommendation_system.domain import LatLng, ScoredCandidate
from recommendation_system.scheduling.context import PlanContext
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
                        and self._open_for_meal(sc, window, wday)):
                    return sc
        if not self.meal_pool:
            return None
        avoid = set(self.ctx.config.meals.avoid_types)
        options = [
            sc for sc in self.meal_pool
            if sc.category in window.categories and sc.place.id not in self.ctx.used_meals
            and sc.place.primary_type not in avoid and not avoid.intersection(sc.place.types)
            and self._open_for_meal(sc, window, wday)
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

    def eat(self, label: str, window: MealWindow) -> None:
        step = self.ctx.config.travel.round_to_min
        start = round_up(max(self.t, window.earliest), step)
        spot = self._pick_spot(window)
        if spot is None:
            self.activities.append(placeholder_meal(label, start, start + window.duration_min))
            self.t = start + window.duration_min
            return
        travel = 0
        if self.location is not None:
            travel = travel_minutes(self.location, spot.place.location, self.ctx.config)
            start = round_up(max(self.t + travel, window.earliest), step)
        self.ctx.used_meals.add(spot.place.id)
        spot.status = "scheduled"
        spot.scheduled_date = self.day.isoformat()
        self.activities.append(to_activity(spot, start, start + window.duration_min, travel, is_meal=True))
        self.location = spot.place.location
        self.t = start + window.duration_min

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
            if self.t >= window.earliest or upcoming_end > window.latest:
                self.pending.pop(0)
                self.eat(label, window)
                continue
            break

    def finish_meals(self) -> None:
        for label, window in self.pending:
            if self.t <= window.latest:
                self.eat(label, window)
        self.pending = []

    def try_visit(self, sc: ScoredCandidate, latest_end: int, max_wait: Optional[int]) -> Optional[int]:
        """Place sc if it fits; returns its start minute, or None (only a meal that came due is kept)."""
        cfg = self.ctx.config
        duration = visit_minutes(sc, cfg)
        buffer = cfg.day.buffer_min if self.has_stop else 0
        travel = travel_minutes(self.location, sc.place.location, cfg) if self.location else 0
        self.meals_due(self.t + buffer + travel + duration)
        if self.location is not None:
            travel = travel_minutes(self.location, sc.place.location, cfg)  # a meal may have moved us
        arrive = round_up(self.t + buffer + travel, cfg.travel.round_to_min)
        start = earliest_open(sc, self.day, arrive, duration, latest_end, cfg.schedule.open_check_step_min)
        if start is None or (max_wait is not None and start - arrive > max_wait):
            return None
        self.activities.append(to_activity(sc, start, start + duration, travel))
        self.t = start + duration
        self.location = sc.place.location
        self.has_stop = True
        return start
