"""What the trip could add or swap: the good places the planner found but didn't schedule, and the planned stops it
scored lowest. Recommendations come from the planner's own scoring of real places (how well each fits the trip's
styles and pace, how well known it is), so suggesting never needs outside knowledge. The traveler makes the change
on the trip page (Additional Activities, or a stop's swap list); the assistant can't."""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from typing import Optional

from pydantic import BaseModel, Field

from recommendation_system.domain.place import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.context.views import compact, day_number
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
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
    day: Optional[int] = Field(default=None, ge=1, description="Only suggestions near this day's stops.")
    categories: list[Category] = Field(default_factory=list, max_length=5,
                                       description="Kinds of place; empty means sights and activities (no meals).")
    limit: int = Field(default=DEFAULT_LIMIT, ge=1, le=MAX_LIMIT)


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


class GetSuggestions(Tool[SuggestionArgs]):
    name = "get_suggestions"
    description = ("Ideas to add or swap, from the places the planner found for this trip but didn't schedule: "
                   "swap_ideas pair a better-fitting place with a planned stop it beats; also_worth_a_look are good "
                   "additions that don't beat a planned stop. Each has how well it fits the trip, why, fame, hours "
                   "and the day it's near.")
    args_model = SuggestionArgs

    def label(self, args: SuggestionArgs) -> str:
        return f"Finding ideas for day {args.day}" if args.day else "Finding ideas for your trip"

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
        candidates = [
            r for r in await ctx.places()
            if r.status in ("suggested", "below_threshold") and r.place_id not in planned_ids
            and r.category not in _NEVER
            and (r.category in wanted if wanted else r.category not in _MEALS)
        ]
        candidates.sort(key=lambda r: (r.status != "suggested", -r.score))
        picked: list[tuple[Recommendation, Optional[tuple[int, float]]]] = []
        for rec in candidates:
            near = _nearest_day(rec, days)
            if args.day is not None and near is None:
                continue
            picked.append((rec, near))
            if len(picked) >= args.limit:
                break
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
            target = (same_day or beaten or [None])[0]
            if target is None:
                also.append(suggestion_view(rec, near))
                continue
            day, activity = target
            used.add(activity.place_id or "")
            swaps.append({"add": suggestion_view(rec, near), "instead_of": planned_view(day, activity),
                          "same_day": bool(near and day_number(day) == near[0])})
        result: dict[str, object] = {
            "found": bool(picked),
            "swap_ideas": swaps,
            "also_worth_a_look": also,
            "lowest_fit_planned_stops": [planned_view(day, a) for day, a in planned[:WEAKEST_PLANNED]],
            "how_to_change": "On the trip page: drag a place from Additional Activities onto a day to add it, or "
                             "open a planned stop's card and use Swap or Remove.",
        }
        if not picked:
            result["note"] = "The planner found no other places of that kind for this trip."
        return result
