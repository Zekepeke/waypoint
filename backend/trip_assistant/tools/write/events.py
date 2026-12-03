"""propose_event (Story 12): pin an event find_events returned this turn, as part of the turn's change draft.

It's placed the way adding a pinned item on the trip page places it (services/pinned_items.add_pinned_item, run
without saving): the same checks (already pinned, overlapping another pinned item, a must-visit in its time, too far
away on a travel day), its stop put in the day at its time, the stops in its way back to the suggestions, a meal
moved if there's room. On Apply it's saved to trip.pinnedItems with the day, in one transaction (changes/service.py).
Nothing is written to the trip here.
"""

from __future__ import annotations

import uuid
from collections.abc import Mapping
from datetime import datetime, timedelta, timezone
from typing import Optional

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator

from app.errors import MustVisitOverlap
from app.schemas.events import EventOut
from app.schemas.pinned_items import PinnedItem, PinnedSourceRef, PinnedVenue
from app.services.pinned_items import without_venue, block_of, overlap_problem, same_source
from app.services.trip_costs import live_costs
from recommendation_system.scheduling.pinned import REACH_KM, km_from_plan, minutes, place_pinned, unreachable_text
from trip_assistant.changes.draft import MIXED
from trip_assistant.changes.schedule import clock
from trip_assistant.changes.verify import verify_plan
from trip_assistant.conflicts.check import conflict_view
from trip_assistant.tools.read.itinerary import _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext
from trip_assistant.tools.write.plan import HHMM, NEXT, WARNED, clock_text

DEFAULT_EVENT_MIN = 150  # as the trip page's events dialog (frontend/src/lib/pinnedEvents.ts)
LAST_MINUTE = 23 * 60 + 59
TICKETMASTER = "ticketmaster"


class ProposeEventArgs(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    event_id: str = Field(min_length=1, max_length=200, validation_alias=AliasChoices("event_id", "id", "event"),
                          description="An id find_events returned this turn.")
    start: Optional[str] = Field(default=None, pattern=HHMM, validation_alias=AliasChoices("start", "time"),
                                 description="HH:MM, only when the event's time isn't announced (ask the traveler).")
    end: Optional[str] = Field(default=None, pattern=HHMM, description="HH:MM it ends; else 2.5 hours after start.")

    @field_validator("start", "end", mode="before")
    @classmethod
    def _as_clock(cls, value: object) -> object:
        return clock_text(value) if isinstance(value, str) else value


class ProposeEvent(Tool[ProposeEventArgs]):
    name = "propose_event"
    description = ("Pin an event from find_events at its time on its day: the stops in its way go back to the "
                   "suggestions. Adds to the proposal; changes nothing.")
    args_model = ProposeEventArgs
    read_only = False

    def label(self, args: ProposeEventArgs) -> str:
        return "Adding the event"

    def label_in(self, args: ProposeEventArgs, ctx: ToolContext) -> str:
        event = ctx.events_seen.get(args.event_id)
        return f"Adding {event.name}" if event else self.label(args)

    async def run(self, args: ProposeEventArgs, ctx: ToolContext) -> Mapping[str, object]:
        event = ctx.events_seen.get(args.event_id)
        if event is None:
            return {"ok": False, "problems": [f"{args.event_id} isn't an event find_events returned this turn."],
                    "note": "Nothing was proposed. Call find_events for its day and use an id it returns."}
        return await pin_event(ctx, event, args.start, args.end)


async def pin_event(ctx: ToolContext, event: EventOut, start_at: Optional[str] = None,
                    end_at: Optional[str] = None) -> Mapping[str, object]:
    """Pin `event` (one find_events returned this turn) into the turn's draft, or say why it can't be; the caller
    holds the draft's lock (registry.dispatch for propose_event; find_events' add=true takes it itself)."""
    snapshot = _snapshot(ctx)
    if (missing := no_plan(snapshot)) is not None:
        return missing
    draft = ctx.change_draft
    if draft.trip_changes is not None:
        return {"ok": False, "problems": [MIXED], "note": "Nothing was proposed."}
    args = ProposeEventArgs(event_id=event.id, start=start_at, end=end_at)
    trip = snapshot.trip
    start = event.local_time or args.start
    if start is None:
        return {"ok": False, "problems": [f"{event.name}'s start time isn't announced yet."],
                "note": "Nothing was proposed. Ask the traveler what time to plan it for."}
    end = args.end or clock(min(minutes(start) + DEFAULT_EVENT_MIN, LAST_MINUTE))
    if end <= start:
        return {"ok": False, "problems": [f"It would end at {end}, before it starts at {start}."],
                "note": "Nothing was proposed."}
    current = list(draft.current_days(snapshot.days))
    on = event.local_date
    day = next((d for d in current if d.date == on), None)
    if not trip.start_date <= on <= trip.end_date or day is None:
        return {"ok": False, "problems": [f"{event.name} is on {on.isoformat()}, not one of this trip's days."],
                "note": "Nothing was proposed."}
    item = PinnedItem(
        id=uuid.uuid4().hex, title=event.name, date=on, start_time=start, end_time=end, timezone=event.timezone,
        venue=PinnedVenue(name=event.venue.name, lat=event.venue.lat, lng=event.venue.lng,
                          place_id=event.venue.place_id),
        kind="event", source_ref=PinnedSourceRef(provider=TICKETMASTER, id=event.id, url=event.url),
        added_by=ctx.user_id, added_at=datetime.now(timezone.utc))
    pins = [*trip.pinned_items, *draft.pin_items]
    if any(same_source(other, item) for other in pins):
        return {"ok": False, "problems": [f"{event.name} is already pinned."], "note": "Nothing was proposed."}
    clash = overlap_problem(item, pins, trip.start_date, trip.end_date)
    if clash:
        return {"ok": False, "problems": [f"{event.name}: {clash}"], "note": "Nothing was proposed."}
    block = block_of(item, trip.start_date, trip.end_date)
    away: Optional[float] = None
    if day.kind != "explore":  # a travel day: the venue has to be near where the drive is at that time
        by_date = {d.date: d for d in current}
        away = km_from_plan(day, block, by_date.get(on - timedelta(days=1)), by_date.get(on + timedelta(days=1)))
        if away is not None and away > REACH_KM:
            return {"ok": False, "problems": [unreachable_text(block, away)], "note": "Nothing was proposed."}
    try:
        placement = place_pinned(day, block, ctx.recommender_config(), away_km=away, must_visit="refuse")
    except MustVisitOverlap as exc:
        return {"ok": False, "problems": [exc.message or "It overlaps a must-visit."],
                "note": "Nothing was proposed. Tell the traveler; moving the must-visit first would make room."}
    venue_days, _ = without_venue([d for d in current if d.date != on], block)
    changed = {placement.day.date: placement.day, **{d.date: d for d in venue_days}}
    days = [changed.get(d.date, d) for d in current]
    forecasts = await ctx.forecasts()
    verdict = verify_plan(snapshot.days, days, None, latest=snapshot.latest, forecasts=forecasts,
                          live=live_costs(trip))
    if verdict.problems:
        return {"ok": False, "problems": verdict.problems, "note": "Nothing was proposed."}
    draft.pin_items.append(item)
    if event.id in ctx.sample_events:
        draft.sample_pins.add(item.id)
    line = f"Add {event.name} on day {day.day_index + 1} at {start}"
    # The days placing it changed are saved as placed (like a replanned day), so Apply writes what was previewed.
    draft.replace_days(days, list(changed.values()), line, verdict.warnings, notes=placement.warnings,
                       conflicts=[conflict_view(c) for c in verdict.conflicts])
    made_way = [d.activity.name for d in placement.displaced]
    out: dict[str, object] = {"ok": True, "event": event.name, "day": day.day_index + 1, "time": f"{start}-{end}",
                              "change_log": draft.summary, "next": NEXT}
    if made_way:
        out["made_way_for"] = made_way
    if draft.warnings:
        out["warnings"] = draft.warnings
        out["next"] = f"{NEXT} {WARNED}"
    return out
