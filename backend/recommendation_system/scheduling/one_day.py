"""Planning one stay day again, around the traveler's settings for it (Story 11; Story 12's replan_day sends the same
DayConstraints). Pure: everything comes in as arguments, nothing is read or written here (api/regenerate_day.py does).

- What stays: the day's pinned items and the traveler's own stops (source "user"), at their times, planned around
  like pinned items (FixedBlock.activity puts each back unchanged), and its must-visits. Stops stored without a
  source read as the planner's.
- What it picks from: the day's own section of the stop (its bubbles), without the places other days have, nor the
  day's current planner stops (it's a different day). Too few left, and it reaches into the whole stop.
- Settings: indoor_only leaves out outdoor places (weather_rules.is_outdoor); a relaxed pace plans this day only at
  the relaxed pace's number of places; avoid leaves out places and kinds of place; exclude_ids leaves out what
  earlier previews offered.
- Meals: other days' restaurants aren't eaten at again; the day's own may be.
- Weather is the day's own stored weather, so a preview and its apply plan the same day. Rain and sunset apply
  through the day's clock as in a full plan (day_clock.py).
- Scores are the stored pool's, which already carry the price penalty the trip was fitted to its budget with.

The day's reasons are made fresh, plus "regenerated" with the settings used. Same inputs, same day.
"""

from __future__ import annotations

import hashlib
import json
from collections.abc import Iterable, Sequence
from dataclasses import replace
from typing import Literal, Optional

from pydantic import ConfigDict, Field

from recommendation_system import budget
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Bubble, LatLng, ResolvedStop, ScoredCandidate
from recommendation_system.engine import give_usual_hours
from recommendation_system.scheduling.context import PlanContext
from recommendation_system.scheduling.pinned import FixedBlock, minutes
from recommendation_system.scheduling.stay import plan_stay
from recommendation_system.scheduling.weather_rules import is_outdoor
from recommendation_system.schemas import (
    Activity,
    Day,
    DayReason,
    DayReasonCode,
    DayWeather,
    GenerateRequest,
    Recommendation,
)
from recommendation_system.schemas.common import CamelModel, PlaceId
from recommendation_system.schemas.conversion import candidate_from_recommendation

ELIGIBLE = ("suggested", "scheduled")
MAX_AVOID = 100


class DayAvoid(CamelModel):
    model_config = ConfigDict(alias_generator=CamelModel.model_config["alias_generator"], populate_by_name=True,
                              extra="forbid")

    place_ids: list[PlaceId] = Field(default_factory=list, max_length=MAX_AVOID)
    categories: list[str] = Field(default_factory=list, max_length=MAX_AVOID)


class DayConstraints(CamelModel):
    """How the traveler wants one day planned again. "default" pace is the trip's own."""

    model_config = ConfigDict(alias_generator=CamelModel.model_config["alias_generator"], populate_by_name=True,
                              extra="forbid")

    pace: Literal["default", "relaxed"] = "default"
    indoor_only: bool = False
    avoid: DayAvoid = Field(default_factory=DayAvoid)


def constraint_problem(constraints: DayConstraints, places: Iterable[Recommendation],
                       config: RecommenderConfig) -> Optional[str]:
    """Why the constraints can't be used with this trip (an unknown kind of place, a place the trip doesn't have), or
    None when they can."""
    unknown = [c for c in constraints.avoid.categories if c not in config.categories]
    if unknown:
        return f"{unknown[0]} isn't a kind of place the planner knows."
    known = {r.place_id for r in places}
    missing = [p for p in constraints.avoid.place_ids if p not in known]
    if missing:
        return f"{missing[0]} isn't one of this trip's places."
    return None


def day_hash(day: Day) -> str:
    """What a preview showed, to check Apply plans the same day."""
    return hashlib.sha1(json.dumps(day.model_dump(mode="json"), sort_keys=True).encode()).hexdigest()[:16]


def _scored(rec: Recommendation) -> ScoredCandidate:
    return ScoredCandidate(candidate=candidate_from_recommendation(rec), score=rec.score,
                           breakdown=dict(rec.score_breakdown), reasons=list(rec.reasons), status=rec.status,
                           rank=rec.rank)


def kept_stop_block(activity: Activity, day: Day, near: LatLng) -> FixedBlock:
    """A traveler's own stop as a block the day is planned around, put back exactly as it was."""
    at = LatLng(activity.location.lat, activity.location.lng) if activity.location is not None else near
    return FixedBlock(pinned_id=f"user:{activity.place_id or activity.name}", title=activity.name, day=day.date,
                      start=minutes(activity.start_time), end=minutes(activity.end_time), location=at,
                      venue_name=activity.name, venue_place_id=activity.place_id, activity=activity,
                      meal=activity.is_meal)


def regenerate_stay_day(
    day: Day,
    other_days: Sequence[Day],
    places: Sequence[Recommendation],
    bubbles: Sequence[Bubble],
    stop: ResolvedStop,
    request: GenerateRequest,
    pinned_blocks: Sequence[FixedBlock],
    weather: Optional[DayWeather],
    constraints: DayConstraints,
    exclude_ids: Iterable[str],
    config: RecommenderConfig,
) -> Day:
    ctx = PlanContext.for_request(request, config)
    if constraints.pace == "relaxed":
        ctx = replace(ctx, activities_per_day=config.pace["relaxed"].activities_per_day)
    kept = [a for a in day.activities if a.source == "user"]
    blocks = [b for b in pinned_blocks if b.day == day.date] + [kept_stop_block(a, day, stop.location) for a in kept]
    ctx.fixed_blocks = {day.date: sorted(blocks, key=lambda b: (b.start, b.end))} if blocks else {}
    ctx.weather_by_stop = {stop.index: {day.date: weather}} if weather is not None else {}

    on_other_days = {a.place_id for d in other_days for a in d.activities if a.place_id}
    ctx.used_meals = {a.place_id for d in other_days for a in d.activities if a.is_meal and a.place_id}
    musts = {a.place_id for a in day.activities if a.must_visit and a.place_id and a.source == "planner"}
    planned_now = {a.place_id for a in day.activities if a.place_id and not a.is_meal} - musts
    leave_out = on_other_days | planned_now | set(exclude_ids) | set(constraints.avoid.place_ids)
    avoid_kinds = set(constraints.avoid.categories)
    meal_kinds = set(config.meals.categories)

    scored = [_scored(r) for r in places if r.status in ELIGIBLE and r.segment == f"stop:{stop.index}"]
    give_usual_hours([sc.candidate for sc in scored], config)

    def wanted(sc: ScoredCandidate) -> bool:
        if sc.place.id in musts:
            return True  # the day's must-visits stay, whatever else is asked
        if sc.candidate.must_visit:  # another day's, or one no day had room for: not this day's to take
            return False
        return (sc.place.id not in leave_out and sc.category not in avoid_kinds
                and not (constraints.indoor_only and is_outdoor(sc, config)))

    activities = [sc for sc in scored if sc.category not in meal_kinds and wanted(sc)]
    meals = [sc for sc in scored if sc.category in meal_kinds and sc.place.id not in on_other_days
             and sc.place.id not in constraints.avoid.place_ids and sc.category not in avoid_kinds
             and (sc.place.id in musts or not sc.candidate.must_visit)]  # another day's must-visit meal stays there

    section = set(day.section.bubbles) if day.section is not None else set()
    in_section = [sc for sc in activities if sc.candidate.bubble_index in section or sc.place.id in musts]
    stop_bubbles = [b for b in bubbles if b.stop_index == stop.index]
    if section and sum(sc.place.id not in musts for sc in in_section) >= ctx.activities_per_day:
        activities, stop_bubbles = in_section, [b for b in stop_bubbles if b.index in section]

    planned = plan_stay([day.date], stop, stop_bubbles, activities, meals, ctx, day.day_index)[0]

    by_id = {sc.place.id: sc.place for sc in scored}
    for activity in planned.activities:
        if activity.source != "user":  # a kept stop keeps its own cost
            budget.price_activity(activity, by_id.get(activity.place_id or ""), stop.country_code, config)
    regenerated = DayReason(code=DayReasonCode.REGENERATED,
                            params={"pace": constraints.pace, "indoor_only": constraints.indoor_only})
    return planned.model_copy(update={
        "stop_name": day.stop_name,
        "weather": day.weather.model_copy(deep=True) if day.weather is not None else None,
        "transit_weather": day.transit_weather,
        "image_url": day.image_url,
        "reasons": [*planned.reasons, regenerated],
    })
