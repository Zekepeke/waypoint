"""The rules every proposed plan edit must pass before the traveler sees it.

apply_plan_edits (recommendation_system/scheduling/edits.py) already refuses what can't be saved at all: a place
that isn't one of the trip's, the same place twice, visits out of time order, a visit when the place is closed.
These are the rules the planner keeps when it builds a day and a hand edit isn't held to, so a model's edit is:
must-visits stay in the trip, a day doesn't go past the trip's pace, visits stay within the waking day, and a
changed visit leaves time to get there. A problem goes back to the model to revise; nothing here changes anything.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.schemas import Activity, Day
from trip_assistant.changes.models import visit_key
from trip_assistant.context.hours import minutes

_NOT_ACTIVITIES = frozenset({"lodging"})


def counts_toward_pace(activity: Activity) -> bool:
    """Pace is how many activities a day holds; meals (and a hotel stop) don't count (defaults.yaml `pace`)."""
    return not activity.is_meal and activity.category not in _NOT_ACTIVITIES


def pace_limit(config: RecommenderConfig, pace: Optional[str]) -> int:
    profile = config.pace.get(pace or "moderate") or config.pace["moderate"]
    return profile.activities_per_day


def _clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def verify_plan(
    before: Sequence[Day], after: Sequence[Day], config: RecommenderConfig, pace: Optional[str],
    relaxing: Optional[date] = None,
) -> list[str]:
    """What's wrong with `after` as an edit of `before`, in words the model can act on ([] when it's fine).
    `relaxing`: the day being made more relaxed, which must end up with fewer activities than it had."""
    problems: list[str] = []
    slots_before = {visit_key(a): (d.date, a.start_time, a.end_time) for d in before for a in d.activities}
    kept = {visit_key(a) for d in after for a in d.activities}

    for day in before:
        for activity in day.activities:
            if activity.must_visit and visit_key(activity) not in kept:
                problems.append(f"{activity.name} is on the traveler's must-visit list and can't be removed. "
                                "Keep it (it can be moved or retimed).")

    limit = pace_limit(config, pace)
    wake, sleep = config.day.wake, config.day.sleep
    by_date = {d.date: d for d in before}
    for day in after:
        old = by_date.get(day.date)
        old_count = sum(counts_toward_pace(a) for a in old.activities) if old else 0
        count = sum(counts_toward_pace(a) for a in day.activities)
        label = f"Day {day.day_index + 1}"
        if count > limit and count > old_count:
            problems.append(f"{label} would have {count} activities; this trip's {pace or 'moderate'} pace allows "
                            f"{limit} a day. Meals don't count toward it, so drop or move an activity, not a meal.")
        if relaxing == day.date and count >= old_count:
            problems.append(f"{label} isn't more relaxed: it still has {count} activities. Drop at least one "
                            "(not a must-visit or a meal).")

        previous: Optional[Activity] = None
        previous_changed = False
        for activity in day.activities:
            changed = slots_before.get(visit_key(activity)) != (day.date, activity.start_time, activity.end_time)
            start, end = minutes(activity.start_time), minutes(activity.end_time)
            if changed and (start < wake or end > sleep):
                problems.append(f"{activity.name} at {activity.start_time}-{activity.end_time} on {label} is outside "
                                f"the waking day ({_clock(wake)}-{_clock(sleep)}).")
            if previous is not None and (changed or previous_changed):
                free = start - minutes(previous.end_time)
                needed = activity.travel_minutes_from_previous
                if free < needed:
                    problems.append(f"{activity.name} on {label} starts {activity.start_time}, but getting there from "
                                    f"{previous.name} (ends {previous.end_time}) takes about {needed} min. "
                                    f"Start it at {_clock(minutes(previous.end_time) + needed)} or later.")
            previous, previous_changed = activity, changed
    return problems
