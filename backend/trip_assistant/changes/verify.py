"""What the traveler should know about a proposed plan edit before they apply it.

The traveler asked for the edit, so the trip's own preferences (its pace, its must-visits, the usual waking day) are
defaults, not limits: an edit can go past them. What's checked here is what would actually get in the way on the day:
a place closed when it's visited, too little time to get from one stop to the next, a long trip across town, and a
must-visit leaving the itinerary (it stays on the must-visit list, so the two would disagree). Those are warnings: the
edit is still proposed, and they show on its card and go back to the model so it can mention them or offer a fix.
The one problem, sent back to the model to revise, is an edit that doesn't do what was asked: a day being made more
relaxed that ends up no lighter. apply_plan_edits (recommendation_system/scheduling/edits.py) already refuses what
can't be saved at all: a place that isn't one of the trip's, the same place twice, visits out of time order.
Nothing here changes anything.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.edits import closed_reason
from recommendation_system.schemas import Activity, Day
from trip_assistant.changes.models import visit_key
from trip_assistant.context.hours import minutes

_NOT_ACTIVITIES = frozenset({"lodging"})
LONG_TRAVEL_MIN = 60  # getting to a changed visit takes at least this long: worth a warning


def counts_toward_pace(activity: Activity) -> bool:
    """Pace is how many activities a day holds; meals (and a hotel stop) don't count (defaults.yaml `pace`)."""
    return not activity.is_meal and activity.category not in _NOT_ACTIVITIES


def is_stop(activity: Activity) -> bool:
    """A visit the traveler makes (an activity or a meal), not a hotel stop."""
    return activity.category not in _NOT_ACTIVITIES


def pace_limit(config: RecommenderConfig, pace: Optional[str]) -> int:
    profile = config.pace.get(pace or "moderate") or config.pace["moderate"]
    return profile.activities_per_day


def _clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


@dataclass
class Verdict:
    problems: list[str] = field(default_factory=list)  # back to the model: the edit doesn't do what was asked
    warnings: list[str] = field(default_factory=list)  # proposed anyway; on the card and back to the model


def verify_plan(before: Sequence[Day], after: Sequence[Day], relaxing: Optional[date] = None) -> Verdict:
    """What the traveler should know about `after` as an edit of `before`, in words the model and the traveler can
    act on. `relaxing`: the day being made more relaxed, which must end up with fewer stops than it had."""
    verdict = Verdict()
    slots_before = {visit_key(a): (d.date, a.start_time, a.end_time) for d in before for a in d.activities}
    kept = {visit_key(a) for d in after for a in d.activities}

    for day in before:
        for activity in day.activities:
            if activity.must_visit and visit_key(activity) not in kept:
                verdict.warnings.append(f"{activity.name} is one of the trip's must-visits; it stays on the "
                                        "must-visit list but won't be on the itinerary.")

    by_date = {d.date: d for d in before}
    for day in after:
        old = by_date.get(day.date)
        label = f"Day {day.day_index + 1}"
        if relaxing == day.date:
            stops_before = sum(is_stop(a) for a in old.activities) if old else 0
            stops = sum(is_stop(a) for a in day.activities)
            if stops >= stops_before:
                verdict.problems.append(f"{label} isn't more relaxed: it still has {stops} stops. Drop at least one.")

        previous: Optional[Activity] = None
        previous_changed = False
        for activity in day.activities:
            changed = slots_before.get(visit_key(activity)) != (day.date, activity.start_time, activity.end_time)
            if changed:
                closed = closed_reason(activity, day.date, activity.start_time, activity.end_time)
                if closed:
                    verdict.warnings.append(f"{closed} It's planned for {label}, "
                                            f"{activity.start_time}-{activity.end_time}.")
            if previous is not None and (changed or previous_changed):
                free = minutes(activity.start_time) - minutes(previous.end_time)
                needed = activity.travel_minutes_from_previous
                if free < needed:
                    verdict.warnings.append(
                        f"Getting from {previous.name} (ends {previous.end_time}) to {activity.name} on {label} "
                        f"takes about {needed} min, but it starts {activity.start_time}; "
                        f"{_clock(minutes(previous.end_time) + needed)} would leave time to get there.")
                elif needed >= LONG_TRAVEL_MIN:
                    verdict.warnings.append(f"Getting from {previous.name} to {activity.name} on {label} takes "
                                            f"about {needed} min.")
            previous, previous_changed = activity, changed
    return verdict
