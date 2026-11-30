"""What the traveler should know about a proposed plan edit before they apply it.

The traveler asked for the edit, so the trip's own preferences (its pace, its must-visits, the usual waking day) are
defaults, not limits: an edit can go past them. What would actually get in the way on the day (a place closed then,
too little time between stops, rain on an outdoor visit, going over budget: conflicts/check.py) is a warning: the
edit is still proposed, and they show on its card and go back to the model so it can mention them or offer a fix.
The one problem, sent back to the model to revise, is an edit that doesn't do what was asked: a day being made more
relaxed that ends up no lighter. apply_plan_edits (recommendation_system/scheduling/edits.py) already refuses what
can't be saved at all: a place that isn't one of the trip's, the same place twice, visits out of time order.
Nothing here changes anything.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Optional

from recommendation_system.budget.lodging import LiveCosts
from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import Activity, Day, DayWeather
from trip_assistant.conflicts.check import Conflict, check_change_set

_NOT_ACTIVITIES = frozenset({"lodging"})


def counts_toward_pace(activity: Activity) -> bool:
    """Pace is how many activities a day holds; meals (and a hotel stop) don't count (defaults.yaml `pace`)."""
    return not activity.is_meal and activity.category not in _NOT_ACTIVITIES


def is_stop(activity: Activity) -> bool:
    """A visit the traveler makes (an activity or a meal), not a hotel stop."""
    return activity.category not in _NOT_ACTIVITIES


def pace_limit(config: RecommenderConfig, pace: Optional[str]) -> int:
    profile = config.pace.get(pace or "moderate") or config.pace["moderate"]
    return profile.activities_per_day


@dataclass
class Verdict:
    problems: list[str] = field(default_factory=list)  # back to the model: the edit doesn't do what was asked
    conflicts: list[Conflict] = field(default_factory=list)  # proposed anyway; on the card and back to the model

    @property
    def warnings(self) -> list[str]:
        return [c.message for c in self.conflicts]


def verify_plan(before: Sequence[Day], after: Sequence[Day], relaxing: Optional[date] = None, *,
                latest: Optional[dict[str, Any]] = None,
                forecasts: Optional[Mapping[date, DayWeather]] = None, live: Optional[LiveCosts] = None) -> Verdict:
    """What the traveler should know about `after` as an edit of `before`, in words the model and the traveler can
    act on (conflicts/check.py). `relaxing`: the day being made more relaxed, which must end up with fewer stops
    than it had."""
    verdict = Verdict(conflicts=check_change_set(before, after, latest=latest, forecasts=forecasts, live=live))
    if relaxing is not None:
        old = next((d for d in before if d.date == relaxing), None)
        new = next((d for d in after if d.date == relaxing), None)
        if new is not None:
            stops_before = sum(is_stop(a) for a in old.activities) if old else 0
            stops = sum(is_stop(a) for a in new.activities)
            if stops >= stops_before:
                verdict.problems.append(f"Day {new.day_index + 1} isn't more relaxed: it still has {stops} stops. "
                                        "Drop at least one.")
    return verdict
