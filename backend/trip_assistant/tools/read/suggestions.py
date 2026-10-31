"""What the trip could add or swap: the good places the planner found but didn't schedule, and the planned stops it
scored lowest. Recommendations come from the planner's own scoring of real places (how well each fits the trip's
styles and pace, how well known it is), so suggesting never needs outside knowledge. A change is drafted with the edit
tools (tools/write) for the traveler to approve, or made by hand on the trip page."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from collections.abc import Set as AbstractSet
from typing import Optional

from pydantic import BaseModel, Field

from recommendation_system.domain.place import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.context.hours import is_open_at, periods_for
from trip_assistant.context.views import compact, day_number
from trip_assistant.tools.read.itinerary import _plain, _snapshot, no_plan
from trip_assistant.tools.read.places import Category
from trip_assistant.tools.registry import Tool, ToolContext

DEFAULT_LIMIT = 6
MAX_LIMIT = 10
WEAKEST_PLANNED = 4
# How far from a day's stops a suggestion can be and still count as "for that day".
NEAR_DAY_KM = {"explore": 3.0, "transit": 20.0}
_NEVER = frozenset({"lodging", "meal"})
_MEALS = frozenset({"restaurant", "cafe"})


class SuggestionArgs(BaseModel):
    day: Optional[int] = Field(default=None, ge=1, description="Only near this day's stops.")
    categories: list[Category] = Field(default_factory=list, max_length=5,
                                       description="Empty: sights, no meals. Outdoors: park, nature, viewpoint, "
                                                   "beach, plaza. Clubs and bars: nightlife.")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)
    instead_of: Optional[str] = Field(default=None, max_length=512,
                                      description="With day: a planned stop to swap out (name or place_id); only "
                                                  "places open in its time slot.")


def _points(day: Day) -> list[LatLng]:
    return [LatLng(a.location.lat, a.location.lng) for a in day.activities if a.location]


def _nearest_day(rec: Recommendation, days: Sequence[Day]) -> Optional[tuple[int, float]]:
    """The day whose stops are closest to this place, and how close (km), if any day is close enough."""
    here = LatLng(rec.location.lat, rec.location.lng)
    best: Optional[tuple[int, float]] = None
    for day in days:
        points = _points(day)
        if not points:
            continue
        km = min(haversine_km(here, p) for p in points)
        if km <= NEAR_DAY_KM.get(day.kind, 3.0) and (best is None or km < best[1]):
            best = (day_number(day), km)
    return best


def fit_word(score: float) -> str:
    """The planner's 0-5 fit score in words: the model compares these reliably, numbers not so much."""
    return "excellent" if score >= 4.5 else "good" if score >= 3.5 else "fair"


def _fame(notability: int) -> Optional[str]:
    return f"covered by {notability} Wikipedia language editions" if notability >= 5 else None


def suggestion_view(rec: Recommendation, near: Optional[tuple[int, float]]) -> dict[str, object]:
    return compact({
        "place_id": rec.place_id,
        "name": rec.name,
        "category": rec.category,
        "fit": fit_word(rec.score),
        "why": rec.reasons[:3],
        "summary": rec.summary,
        "fame": _fame(rec.notability),
        "cost_estimate_usd": rec.estimated_cost_usd,
        "opening_hours": rec.opening_hours or "not listed",
        "near_day": near[0] if near else None,
        # Written out so the day and the distance can't be paired up wrongly.
        "where": f"about {_distance(near[1])} from day {near[0]}'s stops" if near else "not near any day's stops",
    })


def _distance(km: float) -> str:
    return f"{round(km * 1000, -1):.0f} m" if km < 1 else f"{km:.1f} km"


def planned_view(day: Day, activity: Activity) -> dict[str, object]:
    return compact({
        "place_id": activity.place_id,
        "name": activity.name,
        "category": activity.category,
        "day": day_number(day),
        "start": activity.start_time,
        "fit": fit_word(activity.score) if activity.score is not None else None,
        "why": activity.reasons[:2],
        "must_visit": True if activity.must_visit else None,
    })


async def _slot_options(ctx: ToolContext, day: Day, args: SuggestionArgs, wanted: AbstractSet[str],
                        planned_ids: AbstractSet[Optional[str]]) -> dict[str, object]:
    """Places that could take one planned stop's time slot: open for all of it (or hours not listed, which the
    planner treats as open), near that day, best fit first. Unlike swap_ideas, the traveler chose to swap this
    stop, so a candidate needn't outscore it."""
    ref = _plain(args.instead_of or "")
    stop = next((a for a in day.activities if a.place_id == args.instead_of), None) or next(
        (a for a in day.activities if _plain(a.name) == ref), None) or next(
        (a for a in day.activities if ref and ref in _plain(a.name)), None)
    if stop is None:
        return {"found": False, "note": f"No stop called '{args.instead_of}' is on day {day_number(day)}."}
    options: list[dict[str, object]] = []
    candidates = sorted((
        r for r in await ctx.places()
        if r.place_id not in planned_ids
        and r.category not in _NEVER and (r.category in wanted if wanted else r.category not in _MEALS)
    ), key=lambda r: (r.status == "below_threshold", -r.score))
    for rec in candidates:
        open_then = is_open_at(periods_for(rec.opening_hours), day.date, stop.start_time, stop.end_time)
        near = _nearest_day(rec, [day])
        if open_then is False or near is None:
            continue
        options.append({**suggestion_view(rec, near), "open_for_slot": "yes" if open_then else "hours not listed"})
        if len(options) >= args.limit:
            break
    result: dict[str, object] = {"found": bool(options), "swap_out": planned_view(day, stop),
                                 "slot": f"{stop.start_time}-{stop.end_time}", "options": options}
    if not options:
        result["note"] = "No other place of that kind near this day is open then."
    return result


class GetSuggestions(Tool[SuggestionArgs]):
    name = "get_suggestions"
    description = ("The trip page's Additional Activities: places the planner found for this trip but didn't "
                   "schedule. Use for anything to add or swap. swap_ideas pair one "
                   "with a planned stop it beats; also_worth_a_look are additions.")
    args_model = SuggestionArgs

    def label(self, args: SuggestionArgs) -> str:
        return (f"Checking Additional Activities near day {args.day}" if args.day
                else "Checking Additional Activities")

    async def run(self, args: SuggestionArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        days: Sequence[Day] = snapshot.days
        if args.day is not None:
            chosen = snapshot.day(args.day)
            if chosen is None:
                return {"found": False, "note": f"This trip has no day {args.day}; it has days {snapshot.day_numbers}."}
            days = [chosen]
        wanted = set(args.categories)
        planned_ids = {a.place_id for d in snapshot.days for a in d.activities if a.place_id}
        if args.instead_of:
            if args.day is None:
                return {"found": False, "note": "Give the day of the stop to swap out."}
            return await _slot_options(ctx, days[0], args, wanted, planned_ids)
        candidates = [
            # Whether a place is planned is the plan's to say: the scored places are cached per generation, so one
            # an edit took out of the plan can still read "scheduled" there.
            r for r in await ctx.places()
            if r.place_id not in planned_ids
            and r.category not in _NEVER
            and (r.category in wanted if wanted else r.category not in _MEALS)
        ]
        candidates.sort(key=lambda r: (r.status == "below_threshold", -r.score))
        picked: list[tuple[Recommendation, Optional[tuple[int, float]]]] = []
        elsewhere: list[Recommendation] = []  # asked about a day, but nearer other days (or none)
        for rec in candidates:
            near = _nearest_day(rec, days)
            if args.day is not None and near is None:
                elsewhere.append(rec)
                continue
            picked.append((rec, near))
            if len(picked) >= args.limit:
                break
        widened = False
        if args.day is not None and not picked and elsewhere:
            # Nothing of that kind near the day: what the trip has elsewhere beats "there's none" (it's often a short
            # trip across town, and the traveler may not mind which day).
            widened = True
            picked = [(rec, _nearest_day(rec, snapshot.days)) for rec in elsewhere[:args.limit]]
        planned = [
            (day, a) for day in days for a in day.activities
            if a.place_id and not a.is_meal and a.score is not None and not a.must_visit
            and (not wanted or a.category in wanted)
        ]
        planned.sort(key=lambda pair: pair[1].score or 0.0)

        # Swap pairs are worked out here, not by the model: a suggestion is offered "instead of" a planned stop only
        # when the planner scored it higher, preferring a stop on the day it's near; each stop is used once.
        swaps: list[dict[str, object]] = []
        also: list[dict[str, object]] = []
        used: set[str] = set()
        for rec, near in picked:
            beaten = [(d, a) for d, a in planned if (a.score or 0.0) < rec.score and a.place_id not in used]
            same_day = [(d, a) for d, a in beaten if near and day_number(d) == near[0]]
            options = same_day or beaten
            if not options:
                also.append(suggestion_view(rec, near))
                continue
            day, activity = options[0]
            used.add(activity.place_id or "")
            swaps.append({"add": suggestion_view(rec, near), "instead_of": planned_view(day, activity),
                          "same_day": bool(near and day_number(day) == near[0])})
        result: dict[str, object] = {
            "found": bool(picked),
            "swap_ideas": swaps,
            "also_worth_a_look": also,
            "lowest_fit_planned_stops": [planned_view(day, a) for day, a in planned[:WEAKEST_PLANNED]],
            "how_to_change": "Offer to draft it (propose_plan_change), or on the trip page: drag a place from "
                             "Additional Activities onto a day, or use Swap or Remove on a stop's card.",
        }
        if widened:
            result["note"] = (f"None of these is near day {args.day}'s stops; they're elsewhere on the trip "
                              "(see where for each).")
        if not picked:
            result["note"] = "The planner found no other places of that kind for this trip."
        return result
