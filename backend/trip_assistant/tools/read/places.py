"""Real places near a stop on the itinerary (or near where the traveler is at a given time), with distance and
whether they're open then."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Literal, Optional

from pydantic import BaseModel, Field

from trip_assistant.context.anchors import AnchorNotFound, resolve_anchor
from trip_assistant.context.nearby import DEFAULT_RADIUS_KM, MAX_RADIUS_KM, nearby_view, places_near
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext

Category = Literal[
    "restaurant", "cafe", "nightlife", "market", "shopping", "landmark", "viewpoint", "plaza", "museum", "art",
    "performing_arts", "park", "nature", "beach", "entertainment", "family", "spa", "adventure", "worship",
]
HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"


class NearbyArgs(BaseModel):
    day: Optional[int] = Field(default=None, ge=1, description="Day number; with time, searches near where the "
                               "traveler is then; alone, near that day's stop. Needed to know opening hours.")
    time: Optional[str] = Field(default=None, pattern=HHMM, description="Local time HH:MM, e.g. 18:00.")
    end_time: Optional[str] = Field(default=None, pattern=HHMM, description="Optional: must stay open until this time.")
    place_id: Optional[str] = Field(default=None, max_length=512,
                                    description="Search near this place (a place_id from another tool) instead.")
    categories: list[Category] = Field(default_factory=list, max_length=5,
                                       description="Kinds of place; empty means any.")
    radius_km: float = Field(default=DEFAULT_RADIUS_KM, gt=0, le=MAX_RADIUS_KM)
    open_only: bool = Field(default=True, description="Only places known to be open then (needs a day).")


class PlacesNear(Tool[NearbyArgs]):
    name = "places_near"
    description = ("Real places near a stop or near where the traveler is on a day/time, nearest first, with "
                   "straight-line distance and that day's opening hours. With open_only, only places known to be "
                   "open then; places with no hours listed are counted but left out.")
    args_model = NearbyArgs

    def label(self, args: NearbyArgs) -> str:
        what = " and ".join(c.replace("_", " ") for c in args.categories) or "places"
        when = f" on day {args.day}" if args.day else ""
        return f"Finding {what} nearby{when}"

    async def run(self, args: NearbyArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        places = await ctx.places()
        try:
            anchor = resolve_anchor(snapshot, places, place_id=args.place_id, day=args.day, time=args.time)
        except AnchorNotFound as exc:
            return {"found": False, "note": str(exc)}
        day_number = args.day or anchor.day
        plan_day = snapshot.day(day_number) if day_number else None
        result = await places_near(
            snapshot, places, anchor,
            day_date=plan_day.date if plan_day else None,
            start=args.time, end=args.end_time,
            categories=list(args.categories), radius_km=args.radius_km,
            open_only=args.open_only, tomtom=ctx.tomtom,
        )
        view = nearby_view(snapshot, result)
        if plan_day is None and args.open_only:
            notes = view.get("notes")
            view["notes"] = [*(notes if isinstance(notes, list) else []),
                             "No day was given, so opening hours weren't checked."]
        return view
