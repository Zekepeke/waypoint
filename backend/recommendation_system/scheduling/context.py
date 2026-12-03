from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Optional

from recommendation_system.config import MealWindow, RecommenderConfig
from recommendation_system.schemas import DayReason, DayWeather, GenerateRequest

if TYPE_CHECKING:
    from recommendation_system.scheduling.pinned import FixedBlock


@dataclass
class PlanContext:
    """Per-generation scheduling settings and shared state.

    Every day runs from config.day.wake to config.day.sleep (a full day with 8 hours of
    sleep) with breakfast, lunch and dinner; pace only sets activities_per_day. A day the traveler lands starts later
    (day_starts), with only the meals still ahead of it.
    """

    config: RecommenderConfig
    activities_per_day: int
    max_drive_hours: float
    stop_frequency: str = "some"  # road trips: how often to stop on driving days
    used_meals: set[str] = field(default_factory=set)  # restaurants already on the plan
    food_excluded: bool = False
    food_preferred: bool = False
    user_stop_count: Optional[int] = None  # road trips: the first this-many stops are the traveler's, the rest ours
    # The trip's pinned items (events at a fixed time) by day, in time order: a day's clock plans around them
    # (day_clock.py). Empty for a trip without any, which plans exactly as before they existed.
    fixed_blocks: dict[date, list["FixedBlock"]] = field(default_factory=dict)
    # Each stop's weather by date (forecast, typical or override), fetched before planning (api/service.py). Empty
    # when it couldn't be: the trip then plans exactly as without weather. Never part of a place's score.
    weather_by_stop: dict[int, dict[date, DayWeather]] = field(default_factory=dict)
    # Dates a rainy forecast gave another date's day to (stay.py): date -> the date whose day it now has.
    weather_swaps: dict[date, date] = field(default_factory=dict)
    # Why each day is planned as it is (schemas/day_reasons.py), given where the planner decides: the days it traded
    # (stay.py); what rain or sunset changed on the date (day_clock.py, from every time the date was timed: a park
    # that can't end before dark is kept off the day while days are grouped); and what the date's last clock, the one
    # its plan comes from, placed anyway (a must-visit in the rain).
    day_reasons: dict[date, list[DayReason]] = field(default_factory=dict)
    rule_reasons: dict[date, list[DayReason]] = field(default_factory=dict)
    placement_reasons: dict[date, list[DayReason]] = field(default_factory=dict)
    # Days that start late because the traveler lands that day (scheduling/flights.py): the minute the day can be
    # planned from. A day not in it starts at config.day.wake.
    day_starts: dict[date, int] = field(default_factory=dict)
    # Days spent getting there (in the air, or landing too late to do anything): no activities.
    in_transit: frozenset[date] = frozenset()

    @classmethod
    def for_request(cls, request: GenerateRequest, config: RecommenderConfig) -> "PlanContext":
        prefs = request.preferences
        excluded_styles = set(request.excluded_styles) | set(prefs.excluded_styles)
        preferred_styles = set(prefs.styles) if prefs.styles else set()
        return cls(
            config=config,
            activities_per_day=config.pace[prefs.pace].activities_per_day,
            max_drive_hours=prefs.max_drive_hours_per_day or config.road_trip.max_drive_hours_per_day,
            stop_frequency=prefs.stop_frequency,
            food_excluded="food" in excluded_styles,
            food_preferred="food" in preferred_styles,
            user_stop_count=len(request.stops),
        )

    @property
    def wake(self) -> int:
        return self.config.day.wake

    @property
    def sleep(self) -> int:
        return self.config.day.sleep

    def weather_on(self, stop_index: Optional[int], day: date) -> Optional[DayWeather]:
        return self.weather_by_stop.get(stop_index, {}).get(day) if stop_index is not None else None

    def wake_on(self, day: date) -> int:
        """When `day` can be planned from: config.day.wake, or later on a day the traveler lands."""
        return max(self.config.day.wake, self.day_starts.get(day, self.config.day.wake))

    def activities_on(self, day: date) -> int:
        """How many activities `day` is planned with: the pace's number, or on a day that starts late (the traveler
        lands that day) its share of a full day's hours, at least one: landing at 1 PM leaves about half."""
        start = self.wake_on(day)
        if start <= self.config.day.wake:
            return self.activities_per_day
        share = (self.sleep - start) / max(1, self.sleep - self.config.day.wake)
        return max(1, round(self.activities_per_day * share))

    def meal_windows(self) -> list[tuple[str, MealWindow]]:
        return self.config.meals.windows()
