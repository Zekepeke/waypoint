"""find_events (Story 12): what's on near the trip on one of its days, from Story 10's events service (Ticketmaster,
cached; or its sample events in development with EVENTS_FIXTURE=1 and no key). The events it returns are the only
ones propose_event can pin this turn. With add=true (a traveler who asks to add an event without naming one), code
picks the first that fits the time of day asked for and that can be pinned, and adds it to the proposal in the same
call (only for owners and editors)."""

from __future__ import annotations

from collections.abc import Mapping
from datetime import date
import json
from typing import Literal, Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from trip_assistant.tools.day_ref import day_name, find_day
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from app.schemas.events import EventOut
from trip_assistant.tools.registry import Tool, ToolContext
# A module reference, read when an event is added: tools.write.events imports this package (through
# changes.schedule), so its names aren't there yet while this module loads.
import trip_assistant.tools.write.events as write_events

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
    add: bool = Field(default=False, description="Add the first event that fits to the proposal (when they ask to add "
                                                 "one without naming it).")
    time_of_day: Optional[Literal["morning", "afternoon", "evening", "night"]] = Field(
        default=None, description="With add: when it should start (\"Friday night\": night).")


# When an event starting at a time fits "Friday night" and the like (HH:MM ranges, end exclusive).
_TIMES_OF_DAY = {"morning": ("00:00", "12:00"), "afternoon": ("12:00", "17:00"), "evening": ("17:00", "24:00"),
                 "night": ("19:00", "24:00")}
NEXT_PICK = "To add one, call propose_event with its id."


def _fits(event: EventOut, time_of_day: Optional[str]) -> bool:
    if event.local_time is None:
        return False  # no time announced: it can't be placed without asking
    if time_of_day is None:
        return True
    start, end = _TIMES_OF_DAY[time_of_day]
    return start <= event.local_time < end


class FindEvents(Tool[EventsArgs]):
    name = "find_events"
    description = ("Concerts, games, shows and other ticketed events within 25 miles of the trip on one day, with "
                   "their ids for propose_event. Only these events exist; never name others. When the traveler asks "
                   "to add an event without naming one (\"find me a concert Friday night\"), call it with add=true "
                   "and time_of_day: it adds the first that fits to the proposal.")
    args_model = EventsArgs

    def label(self, args: EventsArgs) -> str:
        return f"Finding events on day {args.day}" if args.day else "Finding events"

    def label_in(self, args: EventsArgs, ctx: ToolContext) -> str:
        when = f"{day_name(ctx.trip, args.day, args.on_date)} {args.time_of_day or ''}".rstrip()
        return f"Finding events {when}" + (" to add one" if args.add else "")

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
        if not args.add:
            out["next"] = NEXT_PICK
            return out
        out["added"] = await self._add(events, args.time_of_day, ctx)
        return out

    async def _add(self, events: list[EventOut], time_of_day: Optional[str], ctx: ToolContext) -> object:
        """Pin the first event that fits and can be pinned, as propose_event would, recorded as a propose_event step
        (so the proposal check can leave it out and build the rest again). What was added, or why nothing was."""
        if not ctx.can_edit:
            return {"ok": False, "problems": ["Only the trip's owner and editors can add events."]}
        fitting = [e for e in events if _fits(e, time_of_day)]
        if not fitting:
            return {"ok": False, "problems": [f"None of these starts in the {time_of_day or 'time asked for'}."]}
        problems: list[str] = []
        draft = ctx.change_draft
        async with draft.lock:  # edit tools hold it in dispatch; this read tool takes it to edit
            for event in fitting:
                before = draft.current_days(ctx.snapshot.days if ctx.snapshot else ())
                lines_before = len(draft.summary)
                result = await write_events.pin_event(ctx, event)
                if result.get("ok") is True:
                    draft.record_step("propose_event", json.dumps({"event_id": event.id}), before, lines_before)
                    return result
                problems.extend(str(p) for p in result.get("problems") or [])  # type: ignore[union-attr]
        return {"ok": False, "problems": problems[:3] or ["None of these could be added."]}
