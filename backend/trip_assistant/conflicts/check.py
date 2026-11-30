"""What a proposed itinerary edit runs into on the day, each with the exact reason (Story 10):

  closed      a place visited when it's closed ("Musée d'Orsay is closed on Mondays (Hours: Tu-Su 09:30-18:00)")
  overlap     a visit starting before the one ahead of it ends
  travel      less time between two stops than getting from one to the other takes ("35-min trip ..., but only 10
              min between them")
  far         an hour or more to get to a changed visit (worth knowing, not wrong)
  rain        an outdoor visit at a time rain is likely, with the forecast ("70% chance of rain around 14:00")
  budget      the edit takes the plan over its budget, or further over, by how much
  must_visit  a must-visit leaving the itinerary (it stays on the must-visit list, so the two would disagree)

Only what the edit changed is checked for hours, overlap, travel and weather (a visit that moved, was retimed or was
added, and the stop on either side of it): the plan's own leftovers aren't this change's doing. The traveler asked
for the change, so none of these stop it: they're shown on its card, handed to the model, and conflicts/alternatives.py
looks for a version of the change without them. Nothing here changes anything.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
from typing import Any, Literal, Optional

from recommendation_system.api.service import current_budget
from recommendation_system.budget.lodging import LiveCosts
from recommendation_system.scheduling.edits import closed_reason
from recommendation_system.schemas import Activity, Day, DayWeather
from trip_assistant.changes.models import ConflictView, visit_key
from trip_assistant.context.hours import minutes
from trip_assistant.context.weather import OUTDOOR, RAIN_LIKELY_PCT

ConflictKind = Literal["closed", "overlap", "travel", "far", "rain", "budget", "must_visit"]
# What an alternative must not have (conflicts/alternatives.py): far is only worth knowing, and a must-visit leaving
# is what the traveler asked for.
BLOCKING: frozenset[ConflictKind] = frozenset({"closed", "overlap", "travel", "rain", "budget"})
LONG_TRAVEL_MIN = 60  # getting to a changed visit takes at least this long: worth a warning


@dataclass(frozen=True)
class Conflict:
    kind: ConflictKind
    message: str
    day: Optional[int] = None  # the day number it's on
    visit: Optional[str] = None  # the visit it's about (changes.models.visit_key)
    detail: Mapping[str, object] = field(default_factory=dict)  # minutes, rain chance, amount over budget

    @property
    def key(self) -> tuple[str, Optional[int], Optional[str]]:
        return self.kind, self.day, self.visit


def conflict_view(conflict: Conflict) -> ConflictView:
    detail = {k: v for k, v in conflict.detail.items() if isinstance(v, (int, float, str))}
    return ConflictView(kind=conflict.kind, message=conflict.message, day=conflict.day, detail=detail)


def _clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def rain_chance(activity: Activity, day: Day, forecast: Optional[DayWeather]) -> Optional[tuple[int, Optional[str]]]:
    """The chance of rain when `activity` starts (the hour's forecast, else the day's) and the conditions."""
    weather = day.weather or forecast
    if weather is None:
        return None
    hour = activity.start_time[:2]
    for point in weather.hourly_forecast:
        # Stored as "HH:00" (app/services/weather.py); an ISO time ("2026-11-07T15:00") has its hour after the T.
        # (Read as the ISO form only, no hour ever matched, and every warning gave the day's highest chance.)
        point_hour = point.time.rpartition("T")[2][:2]
        if point_hour == hour and point.precipitation_likelihood is not None:
            return round(point.precipitation_likelihood), point.condition or weather.condition
    if weather.precipitation_likelihood is None:
        return None
    return round(weather.precipitation_likelihood), weather.condition


def _money(usd: float) -> str:
    return f"${usd:,.0f}"


def _budget(before: Sequence[Day], after: Sequence[Day], latest: Optional[dict[str, Any]],
            live: Optional[LiveCosts] = None) -> Optional[Conflict]:
    """`live`: the trip's flights, hotels and rooms (app/services/trip_costs.live_costs), so the figures here are
    each traveler's share as the trip page counts it, their room included."""
    old_plan, new_plan = current_budget(latest, list(before), live), current_budget(latest, list(after), live)
    if old_plan is None or new_plan is None or new_plan.budget_usd is None:
        return None
    budget, old, new = new_plan.budget_usd, old_plan.total_usd, new_plan.total_usd
    if new <= budget or new <= old + 0.5:  # within it, or over already and this doesn't add to it
        return None
    over = new - budget
    what = ("the trip's estimated cost per traveler, their room included,"
            if new_plan.lodging_usd else "the plan's estimated cost")
    message = f"This puts {what} at {_money(new)}, {_money(over)} over the {_money(budget)} budget"
    message += (f" (it was {_money(old)})." if old <= budget else f" (it was already {_money(old - budget)} over).")
    return Conflict("budget", message, detail={"total_usd": round(new), "budget_usd": budget, "over_usd": round(over)})


def check_change_set(
    before: Sequence[Day],
    after: Sequence[Day],
    *,
    latest: Optional[dict[str, Any]] = None,
    forecasts: Mapping[date, DayWeather] | None = None,
    live: Optional[LiveCosts] = None,
) -> list[Conflict]:
    """The conflicts in `after`, the days a change set would leave, as an edit of `before`. `latest` is the plan's
    generation record (for its budget); `forecasts` fill in weather for days the plan has none stored for;
    `live` is what the trip has picked (its flights, hotels and rooms), which the budget is priced with as the trip
    page prices it."""
    conflicts: list[Conflict] = []
    slots_before = {visit_key(a): (d.date, a.start_time, a.end_time) for d in before for a in d.activities}
    kept = {visit_key(a) for d in after for a in d.activities}
    by_date = {d.date: d for d in before}

    for day in before:
        for activity in day.activities:
            if activity.must_visit and visit_key(activity) not in kept:
                conflicts.append(Conflict(
                    "must_visit", f"{activity.name} is one of the trip's must-visits; it stays on the must-visit list "
                    "but won't be on the itinerary.", day.day_index + 1, visit_key(activity)))

    for day in after:
        number, label = day.day_index + 1, f"Day {day.day_index + 1}"
        if by_date.get(day.date) is None:
            continue
        previous: Optional[Activity] = None
        previous_changed = False
        for activity in day.activities:
            key = visit_key(activity)
            changed = slots_before.get(key) != (day.date, activity.start_time, activity.end_time)
            if changed:
                closed = closed_reason(activity, day.date, activity.start_time, activity.end_time)
                if closed:
                    # The weekday is what makes it closed: named here, so an answer never has to work it out.
                    # Says outright that it would be closed then: given only the hours and the day, a model wrote
                    # "closed on Mondays, so it will be open on Day 15 (Monday)" (2026-11-06).
                    conflicts.append(Conflict("closed", f"{closed} {label} is a {day.date.strftime('%A')} "
                                              f"({day.date.strftime('%b')} {day.date.day}), so it would be closed "
                                              f"when planned ({activity.start_time}-{activity.end_time}).",
                                              number, key))
                rain = rain_chance(activity, day, (forecasts or {}).get(day.date))
                if activity.category in OUTDOOR and rain is not None and rain[0] >= RAIN_LIKELY_PCT:
                    conditions = f" ({rain[1].lower()})" if rain[1] else ""
                    weather = day.weather or (forecasts or {}).get(day.date)
                    if weather is not None and weather.is_historical_average:  # too far off for a forecast
                        message = (f"{activity.name} is outdoors, and {label} usually has about a {rain[0]}% chance "
                                   f"of rain around {activity.start_time} (the month's historical average; there's no "
                                   "forecast this far ahead).")
                    else:
                        message = (f"{activity.name} is outdoors, and {label} has a {rain[0]}% chance of rain around "
                                   f"{activity.start_time}{conditions}.")
                    conflicts.append(Conflict("rain", message, number, key, {"rain_chance_pct": rain[0]}))
            if previous is not None and (changed or previous_changed):
                free = minutes(activity.start_time) - minutes(previous.end_time)
                needed = activity.travel_minutes_from_previous
                if free < 0:
                    conflicts.append(Conflict(
                        "overlap", f"{activity.name} ({activity.start_time}-{activity.end_time}) overlaps "
                        f"{previous.name} ({previous.start_time}-{previous.end_time}) on {label}.", number, key))
                elif free < needed:
                    conflicts.append(Conflict(
                        "travel", f"{needed}-min trip from {previous.name} to {activity.name} on {label}, but only "
                        f"{free} min between them ({previous.name} ends {previous.end_time}, {activity.name} starts "
                        f"{activity.start_time}); starting at {_clock(minutes(previous.end_time) + needed)} leaves "
                        "time to get there.", number, key, {"needed_min": needed, "free_min": free}))
                elif needed >= LONG_TRAVEL_MIN:
                    conflicts.append(Conflict("far", f"Getting from {previous.name} to {activity.name} on {label} "
                                              f"takes about {needed} min.", number, key, {"needed_min": needed}))
            previous, previous_changed = activity, changed

    budget = _budget(before, after, latest, live)
    if budget is not None:
        conflicts.append(budget)
    return conflicts
