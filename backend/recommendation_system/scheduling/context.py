from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date
from typing import TYPE_CHECKING, Optional

from recommendation_system.config import MealWindow, RecommenderConfig
from recommendation_system.schemas import GenerateRequest

if TYPE_CHECKING:
    from recommendation_system.scheduling.pinned import FixedBlock


@dataclass
class PlanContext:
    """Per-generation scheduling settings and shared state.

    Every day runs from config.day.wake to config.day.sleep (a full day with 8 hours of
    sleep) with breakfast, lunch and dinner; pace only sets activities_per_day.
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

    def meal_windows(self) -> list[tuple[str, MealWindow]]:
        return self.config.meals.windows()
