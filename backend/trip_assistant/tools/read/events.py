"""find_events (Story 12): what's on near the trip on one of its days, from Story 10's events service (Ticketmaster,
cached; or its sample events in development with EVENTS_FIXTURE=1 and no key). The events it returns are the only
ones propose_event can pin this turn."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from trip_assistant.tools.day_ref import day_name, find_day
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext

MAX_EVENTS = 8  # the free tier's tokens: a day's events in a short list

_UNAVAILABLE = {
    "not_configured": "Events aren't available on this trip (no events provider is set up).",
    "provider_error": "The events provider didn't answer just now. Try again later.",
    "no_location": "The plan doesn't say where the traveler is that day, so there's no area to search.",
}


class EventsArgs(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    day: Optional[int] = Field(default=None, validation_alias=AliasChoices("day", "day_number"),
                               description="The trip day (Day 1 is the first date).")
    on_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("on_date", "date"),
                                    description="Its date, instead of day.")


class FindEvents(Tool[EventsArgs]):
    name = "find_events"
    description = ("Concerts, games, shows and other ticketed events within 25 miles of the trip on one day, with "
                   "their ids for propose_event. Only these events exist; never name others.")
    args_model = EventsArgs

    def label(self, args: EventsArgs) -> str:
        return f"Finding events on day {args.day}" if args.day else "Finding events"

    def label_in(self, args: EventsArgs, ctx: ToolContext) -> str:
        return f"Finding events {day_name(ctx.trip, args.day, args.on_date)}"

    async def run(self, args: EventsArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        target = find_day(snapshot.trip, ctx.change_draft.current_days(snapshot.days), args.day, args.on_date)
        if isinstance(target, str):
            return {"found": False, "note": target}
        if ctx.find_events is None:
            return {"found": False, "note": _UNAVAILABLE["not_configured"]}
        found = await ctx.find_events(target.date)
        if not found.available:
            return {"found": False, "note": _UNAVAILABLE.get(found.reason or "", "Events aren't available now.")}
        events = found.events[:MAX_EVENTS]
        for event in events:
            ctx.events_seen[event.id] = event
            if found.source == "fixture":
                ctx.sample_events.add(event.id)
        out: dict[str, object] = {
            "found": bool(events), "day": target.day_index + 1, "date": target.date.isoformat(),
            "events": [{"id": e.id, "name": e.name, "time": e.local_time or "time not announced",
                        "venue": e.venue.name, "kind": e.classification} for e in events],
        }
        if found.source == "fixture":
            out["note"] = "These are sample events (development data), not real listings: say so."
        return out
