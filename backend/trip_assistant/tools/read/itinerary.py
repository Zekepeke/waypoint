"""The itinerary itself: one day's schedule, finding a place or kind of stop in it, and one place's details."""

from __future__ import annotations

import re
import unicodedata
from collections.abc import Mapping
from typing import Optional, Union

from pydantic import BaseModel, Field

from recommendation_system.schemas import Activity, Recommendation
from trip_assistant.context.snapshot import TripSnapshot
from trip_assistant.context.views import day_number, day_view, place_details_view
from trip_assistant.tools.registry import Tool, ToolContext

MAX_MATCHES = 10


def _snapshot(ctx: ToolContext) -> TripSnapshot:
    if ctx.snapshot is None:
        raise RuntimeError("tool context has no trip snapshot")
    return ctx.snapshot


def no_plan(snapshot: TripSnapshot) -> Optional[dict[str, object]]:
    """The answer for any itinerary question when there's no real itinerary to read."""
    if snapshot.plan_state == "not_generated":
        return {"found": False, "note": "This trip has no itinerary yet; it needs to be generated on the trip page."}
    if snapshot.plan_state == "placeholder":
        return {"found": False, "note": "This trip's itinerary couldn't be built from real places (it's a placeholder "
                                        "plan). Regenerating it on the trip page should fix that."}
    return None


class DayArgs(BaseModel):
    day: int = Field(ge=1, description="Day number as the trip page shows it; Day 1 is the first date.")


class GetDay(Tool[DayArgs]):
    name = "get_day"
    description = ("One day in detail: travel between its stops, weather, costs. Its stops and their times are already "
                   "in the Trip section; don't call this just for those.")
    args_model = DayArgs

    def label(self, args: DayArgs) -> str:
        return f"Checking day {args.day}"

    async def run(self, args: DayArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        view = day_view(snapshot, args.day)
        if view is None:
            return {"found": False, "note": f"This trip has no day {args.day}; it has days {snapshot.day_numbers}."}
        return {"found": True, **view}


def _plain(text: str) -> str:
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    return re.sub(r"[\W_]+", " ", text).strip()


class FindArgs(BaseModel):
    query: str = Field(min_length=2, max_length=80,
                       description="A place name (or part of one) or a kind of stop, e.g. 'Louvre', 'museum', 'dinner'.")


_MEALS = {"breakfast": ("05:00", "10:59"), "brunch": ("09:00", "12:59"), "lunch": ("11:00", "15:59"),
          "dinner": ("16:00", "23:59"), "meal": ("00:00", "23:59")}


class FindInItinerary(Tool[FindArgs]):
    name = "find_in_itinerary"
    description = ("Where and when something is on the itinerary, by name or kind of place, with its address. For what's "
                   "on a day and when (meals included), the Trip section already says.")
    args_model = FindArgs

    def label(self, args: FindArgs) -> str:
        return f"Looking for {args.query} in your itinerary"

    async def run(self, args: FindArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        query = _plain(args.query)
        meal_window = _MEALS.get(query)
        matches: list[dict[str, object]] = []
        for day in snapshot.days:
            for activity in day.activities:
                hit = query in _plain(activity.name) or query == _plain(activity.category) or (
                    meal_window is not None and activity.is_meal
                    and meal_window[0] <= activity.start_time <= meal_window[1]
                )
                if hit:
                    matches.append({
                        "day": day_number(day), "date": day.date.isoformat(), "start": activity.start_time,
                        "end": activity.end_time, "place_id": activity.place_id, "name": activity.name,
                        "category": activity.category, **({"meal": True} if activity.is_meal else {}),
                    })
        if not matches:
            return {"found": False, "query": args.query,
                    "note": f"Nothing on the itinerary matches '{args.query}'."}
        return {"found": True, "query": args.query, "matches": matches[:MAX_MATCHES],
                **({"more_matches": len(matches) - MAX_MATCHES} if len(matches) > MAX_MATCHES else {})}


class PlaceArgs(BaseModel):
    place_id: Optional[str] = Field(default=None, min_length=1, max_length=512,
                                    description="A place_id from another tool's result.")
    name: Optional[str] = Field(default=None, min_length=2, max_length=120,
                                description="Or the place's name (or part of it), when there's no place_id.")


MAX_NAME_MATCHES = 5


class GetPlaceDetails(Tool[PlaceArgs]):
    name = "get_place_details"
    description = ("Any place in the trip's data by place_id or name, on the itinerary or not: what it is, "
                   "address, phone, website, hours, cost, and when it's visited.")
    args_model = PlaceArgs

    def label(self, args: PlaceArgs) -> str:
        return f"Looking up {args.name}" if args.name else "Looking up place details"

    async def run(self, args: PlaceArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        found = await find_place(ctx, args.place_id, args.name)
        if isinstance(found, dict):
            return found
        return {"found": True, **place_details_view(snapshot, found)}


Place = Union[Activity, Recommendation]


async def find_place(ctx: ToolContext, place_id: Optional[str], name: Optional[str]) -> Union[Place, dict[str, object]]:
    """A place in the itinerary or among the trip's other places, by id or by name (exact, then partial; the
    itinerary first). When it can't settle on one place, the answer to give instead: not found, or the matches."""
    snapshot = _snapshot(ctx)
    if not place_id and not name:
        return {"found": False, "note": "Give a place_id or a name."}
    itinerary: list[Place] = [a for d in snapshot.days for a in d.activities if a.place_id]
    others: list[Place] = list(await ctx.places())
    if place_id:
        match = next((p for p in itinerary if p.place_id == place_id), None) or next(
            (p for p in others if p.place_id == place_id), None)
        if match is None:
            return {"found": False, "note": f"No place with id {place_id} is part of this trip's data."}
        return match
    wanted = _plain(name or "")
    exact = [p for p in itinerary if _plain(p.name) == wanted] or [p for p in others if _plain(p.name) == wanted]
    if len(exact) == 1:
        return exact[0]
    partial = exact or [p for p in itinerary if wanted in _plain(p.name)] or [
        p for p in others if wanted in _plain(p.name)]
    unique = list({p.place_id: p for p in partial}.values())
    if len(unique) == 1:
        return unique[0]
    if not unique:
        return {"found": False, "note": f"No place called '{name}' is part of this trip's data."}
    return {
        "found": False,
        "note": f"Several places match '{name}'; ask again with one of these place_ids.",
        "matches": [{"place_id": p.place_id, "name": p.name, "category": p.category, "address": p.address}
                    for p in unique[:MAX_NAME_MATCHES]],
    }
