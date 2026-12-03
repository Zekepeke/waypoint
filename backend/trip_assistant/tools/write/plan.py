"""Edit tools for the itinerary: remove, add, swap, move or retime visits, and make a day more relaxed.

Each call does what the traveler asked as closely as it can: their pace, must-visits and usual day are defaults,
not limits. It works out the new days, checks them the way saving a hand edit would (apply_plan_edits, run without
saving; opening hours aside) and for what would get in the way on the day (changes/verify.py), and adds them to the
turn's change draft. As on the trip page, a visit put somewhere pushes the ones after it later rather than being
refused for lack of room. A closed place or a tight connection is a warning that goes on the card; only an edit that
can't be made at all (a place the trip's data doesn't have, a day that runs out before midnight) comes back to the
model to revise.
A booking (from a file the traveler shared, or one they mention) goes in at its fixed day and time, at a place of the
trip's or any place search_places finds on the trip (changes/booking.py), without planning the trip again.
Nothing is written to the trip: the traveler sees the draft as a preview card and applies or discards it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal, Optional, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, ValidationError, field_validator, model_validator

from app.errors import PlacesUnavailable, PlanEditInvalid
from recommendation_system.scheduling.edits import activity_from_recommendation, apply_plan_edits
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.changes.draft import MIXED, build_preview, plan_edit_from
from trip_assistant.changes.schedule import (
    LAST_END,
    Plan,
    Problem,
    day_number_of,
    default_minutes,
)
from trip_assistant.changes.models import PlaceRef, visit_key
from trip_assistant.conflicts.alternatives import find_alternatives
from trip_assistant.conflicts.check import conflict_view
from trip_assistant.changes.verify import counts_toward_pace, is_stop, pace_limit, verify_plan
from app.services.trip_costs import live_costs
from trip_assistant.context.hours import minutes
from trip_assistant.tools.read.itinerary import _plain, _snapshot, no_plan
from trip_assistant.tools.registry import Tool, ToolContext

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
MAX_OPS = 8
# Shown when an op is missing what it needs, so the model's next call has the right shape.
OP_SHAPES = ('Each op looks like {"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}, '
             '{"op":"remove","stop":"..."}, {"op":"add","new_place":"...","day":2}, '
             '{"op":"move","stop":"...","day":3,"start":"14:00"}, {"op":"retime","stop":"...","start":"15:00"} or '
             '{"op":"retime","stop":"...","minutes":180}, or {"op":"book","new_place":"...","day":2,"start":"19:30",'
             '"end":"21:00"} for a reservation or ticket at its booked time (add/move/retime/book take "end" or '
             '"minutes" for how long).')
NOT_FOUND = ("'{ref}' isn't one of this trip's places. For a reservation or ticket at a set time there, use op book "
             "with new_place (it finds the place itself). Otherwise pick one from get_suggestions or places_near; for a "
             "place the trip's data doesn't have, find it with search_places and propose it as a must-visit with "
             "propose_trip_change (applying plans the itinerary again with it in).")
NEXT = ("The traveler now sees this change as a card under your answer, with its steps and an Apply button; nothing "
        "has changed yet. Answer with a short comment (why this option, alternatives in a line); word it as a "
        "suggestion (\"I'd swap X for Y: ...\"), never as done; don't repeat the steps or ask them to approve.")
ALTERNATIVES = ("The card also offers each of these alternatives, checked to avoid those warnings, with its own Apply "
                "next to the change as asked: name them in a line so the traveler can pick one.")
WARNED = ("The card also shows these warnings. Mention each in a short line, and if an easy fix keeps what they asked "
          "for (a later start, a day it's open), offer it as an alternative; don't refuse or water down the change.")


_CLOCK = re.compile(r"^(?:\d{4}-\d{2}-\d{2}[T ])?(\d{1,2})(?::?(\d{2}))?(?::\d{2})?\s*([ap]\.?m\.?)?$", re.I)


def clock_text(value: str) -> str:
    """A time as models and booking files write it ("19:30:00", "7:30 PM", "7pm", "1930", "2026-11-03T19:30") as
    HH:MM; anything else is left for the pattern to refuse (seen in evals, 2026-11-02)."""
    match = _CLOCK.match(value.strip())
    if not match:
        return value
    hours, mins, half = int(match.group(1)), int(match.group(2) or 0), (match.group(3) or "").lower()
    if half.startswith("p") and hours < 12:
        hours += 12
    elif half.startswith("a") and hours == 12:
        hours = 0
    return f"{hours:02d}:{mins:02d}" if hours < 24 and mins < 60 else value


_DATED = re.compile(r"^(\d{4}-\d{2}-\d{2})[T ]")
_START_KEYS = ("start", "time", "start_time", "at", "slot", "new_start", "new_time", "new_start_time")
_CLOCK_PART = r"\d{1,2}(?::\d{2})?\s*(?:[ap]\.?m\.?)?"
_RANGE = re.compile(rf"^\s*({_CLOCK_PART})\s*(?:-|–|—|to)\s*({_CLOCK_PART})\s*$", re.I)
_LENGTH = re.compile(r"^(?:(\d+)\s*h(?:ours?|rs?)?)?\s*(?:(\d+)\s*m(?:in(?:ute)?s?)?)?$", re.I)


def length_minutes(value: str) -> object:
    """A length as written ("105", "105 min", "1h45m", "1 hour 45 minutes", "1:45") in minutes; anything else is
    left for validation to refuse."""
    text = value.strip()
    if text.isdigit():
        return int(text)
    hours, _, mins = text.partition(":")
    if hours.isdigit() and mins.isdigit():
        return int(hours) * 60 + int(mins)
    match = _LENGTH.match(text)
    if match and (match.group(1) or match.group(2)):
        return int(match.group(1) or 0) * 60 + int(match.group(2) or 0)
    return value


# One edit. The names models reach for when they don't read the schema closely ("type", "remove", "add") are accepted
# too (seen in evals, 2026-10-30), so a call isn't refused over wording; so are a date for the day, "time" or
# "new_start" for the start and "1h45m" for a length (2026-11-02). (No docstring: it would be sent to the model.)
class PlanOp(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    op: Literal["remove", "add", "replace", "move", "retime", "book"] = Field(
        validation_alias=AliasChoices("op", "type", "action"))
    stop: Optional[str] = Field(default=None, max_length=512,
                                validation_alias=AliasChoices("stop", "place", "remove", "target", "from_place",
                                                              "from", "old_place", "current_place"),
                                description="The planned stop to remove, replace, move or retime (name or place_id).")
    new_place: Optional[str] = Field(default=None, max_length=512,
                                     validation_alias=AliasChoices("new_place", "add", "with", "replacement",
                                                                   "to_place", "to", "replace_with", "venue",
                                                                   "place_name", "restaurant"),
                                     description="add/replace/book: the place to put in (name or place_id).")
    day: Optional[int] = Field(default=None, ge=1,
                               validation_alias=AliasChoices("day", "new_day", "to_day", "target_day", "day_number"),
                               description="add/move/book: the day it goes on.")
    on_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("on_date", "date", "new_date"),
                                    description="add/move/book: the date it goes on, instead of day.")
    start: Optional[str] = Field(default=None, pattern=HHMM,
                                 validation_alias=AliasChoices("start", "time", "start_time", "at", "new_start",
                                                               "new_time", "new_start_time"),
                                 description="add/move/retime: HH:MM; else the first free slot. book: required.")
    end: Optional[str] = Field(default=None, pattern=HHMM, validation_alias=AliasChoices("end", "end_time", "until", "new_end",
                                                             "new_end_time"),
                               description="add/move/retime/book: HH:MM it ends (with start; retime keeps its start).")
    minutes: Optional[int] = Field(default=None, ge=5, le=LAST_END,
                                   validation_alias=AliasChoices("minutes", "duration", "duration_min", "length",
                                                                 "duration_minutes", "length_minutes", "duration_mins"),
                                   description="add/move/retime/book: how long it lasts, instead of end.")
    address: Optional[str] = Field(default=None, max_length=300,
                                   description="book: the address on the reservation or ticket, as written there.")

    @model_validator(mode="before")
    @classmethod
    def _split_range(cls, data: object) -> object:
        """A time written as a range ("time": "19:30-21:00") is a start and an end."""
        if not isinstance(data, dict):
            return data
        if not any(data.get(k) for k in ("day", "on_date", "date")):  # a start written with its date gives the day
            for key in _START_KEYS:
                dated = _DATED.match(data[key]) if isinstance(data.get(key), str) else None
                if dated:
                    data = {**data, "on_date": dated.group(1)}
                    break
        for key in _START_KEYS:
            match = _RANGE.match(data[key]) if isinstance(data.get(key), str) else None
            if match:
                return {**{k: v for k, v in data.items() if k not in _START_KEYS},
                        "start": match.group(1), "end": data.get("end") or data.get("end_time") or match.group(2)}
        return data

    @model_validator(mode="after")
    def _replacing_with_itself_is_a_move(self) -> "PlanOp":
        """"Replace X with X on day N" (how models often write "move X to day N", seen 2026-11-06): a move. It costs
        a whole round to be told so, which on a busy model can run the turn out of time. Without a day it stays as
        written (and is refused with how to move it): a retime would keep it on the wrong day."""
        if (self.op == "replace" and self.stop and self.new_place and (self.day or self.on_date)
                and _plain(self.stop) == _plain(self.new_place)):
            self.op, self.new_place = "move", None
        return self

    @field_validator("start", "end", mode="before")
    @classmethod
    def _as_clock(cls, value: object) -> object:
        return clock_text(value) if isinstance(value, str) else value

    @field_validator("minutes", mode="before")
    @classmethod
    def _as_minutes(cls, value: object) -> object:
        return length_minutes(value) if isinstance(value, str) else value


class PlanChangeArgs(BaseModel):
    ops: list[PlanOp] = Field(min_length=1, max_length=MAX_OPS)


def _matching(recs: Sequence[Recommendation], ref: str) -> list[Recommendation]:
    wanted = _plain(ref)
    return [r for r in recs if r.place_id == ref] or [r for r in recs if _plain(r.name) == wanted] or [
        r for r in recs if wanted and wanted in _plain(r.name)]


async def _new_visit(ctx: ToolContext, plan: Plan, ref: str, places: Sequence[Recommendation]) -> Activity:
    """A place to put into the plan: one of the trip's scored places (or a stop already planned that this draft
    removed). A stored place the traveler excluded, or one listed as closed for good, goes in too when it's asked
    for by name, with a warning."""
    wanted = _plain(ref)
    snapshot = _snapshot(ctx)
    matches: list[Union[Recommendation, Activity]] = list(_matching(places, ref))
    if not matches:  # a stop the stored plan has: it can be put back
        stored = [a for d in snapshot.days for a in d.activities if a.place_id]
        matches = [a for a in stored if a.place_id == ref or _plain(a.name) == wanted]
    if not matches:  # a place set aside after the plan was made: excluded, or listed as closed
        usable = {r.place_id for r in places}
        matches = [r for r in _matching(await ctx.stored_places(), ref) if r.place_id not in usable]
        for rec in matches[:1]:
            if snapshot.is_excluded(rec.place_id, rec.name, rec.wikidata, rec.town):
                plan.notes.append(f"{rec.name} is on the trip's excluded places, so planning the trip again would "
                                  "leave it out until it's taken off that list.")
            else:
                plan.notes.append(f"{rec.name} is listed as permanently closed.")
    unique = list({m.place_id: m for m in matches}.values())
    if not unique:
        if any(_plain(x.name) == wanted for x in snapshot.trip.excluded_locations if x.name):
            raise Problem(f"'{ref}' is on the trip's excluded places, so the planner left it out of the trip's data. "
                          "To bring it back, propose_trip_change with remove_excluded (and add_must_visit to be sure "
                          "it's on the itinerary): applying plans the itinerary again.")
        raise Problem(NOT_FOUND.format(ref=ref))
    if len(unique) > 1:
        names = ", ".join(f"{m.name} (place_id {m.place_id})" for m in unique[:5])
        raise Problem(f"Several places match '{ref}': {names}. Use the place_id.")
    found = unique[0]
    if plan.is_planned(found.place_id):
        day, planned = plan.find(found.place_id or found.name)
        raise Problem(f"{found.name} is already in the itinerary (day {day_number_of(plan, day)}, {planned.start_time}). To "
                      f'put it on another day or time, move it: {{"op":"move","stop":"{found.name}","day":N}}.')
    if isinstance(found, Recommendation):
        if found.category == "lodging":
            raise Problem(f"{found.name} is lodging, not a stop to schedule.")
        return activity_from_recommendation(found, plan.config)
    return found


def _street(address: Optional[str]) -> list[str]:
    """The words of an address's street part ("21 Via dei Giubbonari" of "21 Via dei Giubbonari, Rome, Lazio"),
    plain; [] when there's too little of it to tell places apart by."""
    words = _plain((address or "").split(",")[0]).split()
    return words if len(words) >= 2 else []


def _at_booked_address(address: Optional[str], booking_text: str) -> bool:
    """Whether the booking (its address, or the files shared in the conversation) gives this street and number."""
    street = _street(address)
    return bool(street) and set(street) <= set(booking_text.split())


def _booking_text(ctx: ToolContext, address: Optional[str]) -> str:
    """What says where a booking is: the address the model passed, and the files shared in this conversation (a
    reservation's address is in them), plain."""
    return _plain(" ".join([address or "", *(f.block or f.replay for f in ctx.shared_files.values())]))


def _elsewhere(address: Optional[str], booking_text: str) -> bool:
    """The booking says where it is, and this place's street isn't it."""
    return bool(booking_text) and bool(_street(address)) and not _at_booked_address(address, booking_text)


def _schedulable(rec: Recommendation, plan: Plan) -> Activity:
    if rec.category == "lodging":
        raise Problem(f"{rec.name} is lodging, not a stop to schedule.")
    return activity_from_recommendation(rec, plan.config)


async def _booked_visit(ctx: ToolContext, plan: Plan, ref: str, address: Optional[str] = None) -> Activity:
    """The place a booking is at: one of the trip's (by place_id or exact name), else one search_places finds on the
    trip, loaded as a new place for the trip (changes/booking.py). Names are shared (a bakery, a cafe and a
    restaurant all called Roscioli, the restaurant's reservation titled just "Roscioli"), so when the booking gives
    an address (the op's, or a file shared in the conversation), the place at that street and number wins over the
    one whose name matches exactly."""
    wanted = _plain(ref)
    booking_text = _booking_text(ctx, address)
    stored = await ctx.stored_places()
    by_id = [r for r in stored if r.place_id == ref]
    known = by_id or [r for r in stored if _plain(r.name) == wanted]
    if len(known) == 1 and (by_id or not _elsewhere(known[0].address, booking_text)):
        return _schedulable(known[0], plan)
    found = [p for p in ctx.searched.values() if p.place_id == ref]
    if not found and ctx.search_places is not None:
        try:
            on_trip, off_trip = await ctx.search_places(_snapshot(ctx).trip, ref)
        except PlacesUnavailable:
            raise Problem("Place search isn't available right now, so a place the trip's data doesn't have can't "
                          "be booked. Try again in a moment.") from None
        for place in on_trip:
            ctx.searched[place.place_id] = PlaceRef(place_id=place.place_id, name=place.name)
        at_address = [p for p in on_trip if _at_booked_address(p.address, booking_text)] if booking_text else []
        if len(at_address) == 1:
            found = at_address
        elif len(known) == 1:  # nothing found at the booking's address: the trip's own place of that name
            return _schedulable(known[0], plan)
        else:
            found = [p for p in on_trip if _plain(p.name) == wanted] or (on_trip if len(on_trip) == 1 else [])
        if not on_trip and off_trip:
            raise Problem(f"{off_trip[0].name} isn't on this trip: {off_trip[0].reason}.")
        if len(found) != 1 and on_trip:
            names = ", ".join(f"{p.name} ({p.address or p.place_id}, place_id {p.place_id})" for p in on_trip[:5])
            raise Problem(f"Several places match '{ref}': {names}. Book it by its place_id.")
    elif not found:
        found = [p for p in ctx.searched.values() if _plain(p.name) == wanted]
    if len(found) != 1:
        raise Problem(f"'{ref}' isn't one of this trip's places and search_places didn't find it on the trip. Search "
                      "for it by its name as the file or traveler gives it, then book it by the place_id it returns.")
    if ctx.load_place is None:
        raise Problem("Places can't be looked up right now; try again in a moment.")
    rec = ctx.change_draft.new_places.get(found[0].place_id) or await ctx.load_place(found[0].place_id)
    if rec is None:
        raise Problem(f"{found[0].name} couldn't be loaded; try again in a moment.")
    ctx.change_draft.new_places[rec.place_id] = rec
    return activity_from_recommendation(rec, plan.config)


def _planned_meals_over(plan: Plan, i: int, start: str, length: int) -> list[Activity]:
    """The planner's meals on day `i` that a visit from `start` for `length` minutes would overlap."""
    begin, end = minutes(start), minutes(start) + length
    return [a for a in plan.visits[i] if a.is_meal and a.source not in ("pinned", "user") and not a.must_visit
            and minutes(a.start_time) < end and begin < minutes(a.end_time)]


def _planned(plan: Plan, ref: str, places: Sequence[Recommendation]) -> Optional[str]:
    """The place_id of the planned stop `ref` names, if it names exactly one already on the itinerary."""
    by_id = [a for day in plan.visits for a in day if a.place_id and a.place_id == ref]
    if by_id:
        return by_id[0].place_id
    ids = {r.place_id for r in _matching(places, ref)}
    wanted = _plain(ref)
    planned = {a.place_id for day in plan.visits for a in day
               if a.place_id and (a.place_id in ids or _plain(a.name) == wanted)}
    return next(iter(planned)) if len(planned) == 1 else None



def _length(op: PlanOp, name: str, start: Optional[str], default: int) -> int:
    """How long the visit lasts: `minutes`, else `end` minus its start, else `default`."""
    if op.minutes is not None:
        return op.minutes
    if op.end is None:
        return default
    if start is None:
        raise Problem(f"Give {name} a start with its end, or say how long it lasts (minutes). {OP_SHAPES}")
    length = minutes(op.end) - minutes(start)
    if length <= 0:
        raise Problem(f"{name} would end ({op.end}) before it starts ({start}).")
    return length


async def _run_op(ctx: ToolContext, plan: Plan, op: PlanOp, places: Sequence[Recommendation]) -> str:
    config = plan.config
    if op.day is None and op.on_date is not None:
        op = op.model_copy(update={"day": plan.day_on(op.on_date)})
    if op.op == "book":
        ref = op.new_place or op.stop
        if not ref:
            raise Problem(f"Say which place the booking is at (new_place). {OP_SHAPES}")
        if op.day is None or op.start is None:
            raise Problem(f"A booking is at a fixed time: give its day and start (HH:MM) as booked. {OP_SHAPES}")
        if op.new_place and op.stop and _plain(op.new_place) != _plain(op.stop):
            # A booking with a planned stop too: the booking takes that stop's place ("book Septime instead of the
            # planned dinner"), as models write it (evals, 2026-11-02).
            i, replaced = plan.find(op.stop)
            plan.remove(i, replaced)
            booked = await _run_op(ctx, plan, op.model_copy(update={"stop": None}), places)
            return f"{booked} instead of {replaced.name}"
        i = plan.day_at(op.day)
        planned = _planned(plan, ref, places)
        if planned is not None:  # already on the itinerary: booking it means moving it to the booked time
            ctx.change_draft.booked.add(planned)
            same_day = plan.find(planned)[0] == i
            return await _run_op(ctx, plan, op.model_copy(update={
                "op": "retime" if same_day else "move", "stop": planned, "new_place": None,
                "day": None if same_day else op.day}), places)
        visit = await _booked_visit(ctx, plan, ref, op.address)
        length = _length(op, visit.name, op.start, default_minutes(visit, config))
        # Story 12: a booking at the time the traveler gave takes the place of a planned meal it overlaps (the
        # planner's, not a pinned item, a must-visit or their own stop): they won't eat dinner twice.
        meals = _planned_meals_over(plan, i, op.start, length)
        for meal in meals:
            plan.remove(i, meal)
        placed = plan.place(i, visit, op.start, length)
        ctx.change_draft.booked.add(visit_key(placed))
        instead = f" instead of {', '.join(m.name for m in meals)}" if meals else ""
        return f"Book {placed.name} on day {op.day}, {placed.start_time}-{placed.end_time}{instead}"
    if op.op == "add":
        ref = op.new_place or op.stop
        if not ref:
            raise Problem(f"Say which place to add (new_place). {OP_SHAPES}")
        planned = _planned(plan, ref, places)
        if planned is not None:  # already on the itinerary: "add" it where it's wanted means moving or retiming it
            again = op.model_copy(update={"op": "move" if op.day is not None else "retime", "stop": planned,
                                          "new_place": None})
            return await _run_op(ctx, plan, again, places)
        if op.day is None:
            raise Problem(f"Say which day to add {ref} to. {OP_SHAPES}")
        i = plan.day_at(op.day)
        visit = await _new_visit(ctx, plan, ref, places)
        placed = plan.place(i, visit, op.start, _length(op, visit.name, op.start, default_minutes(visit, config)))
        return f"Add {placed.name} to day {op.day}, {placed.start_time}-{placed.end_time}"

    if not op.stop:
        raise Problem(f"Say which planned stop to {op.op} (stop). {OP_SHAPES}")
    i, current = plan.find(op.stop)
    if op.op == "remove":
        plan.remove(i, current)
        return f"Remove {current.name} from day {day_number_of(plan, i)}"
    if op.op == "replace":
        if not op.new_place:
            raise Problem(f"Say which place should replace {current.name} (new_place). {OP_SHAPES}")
        visit = await _new_visit(ctx, plan, op.new_place, places)
        plan.remove(i, current)
        # Into the same slot even if it's closed then or a stretch to reach: verify_plan warns about either.
        plan.put(i, visit.model_copy(update={"start_time": current.start_time, "end_time": current.end_time}))
        return (f"Swap {current.name} for {visit.name} on day {day_number_of(plan, i)}, "
                f"{current.start_time}-{current.end_time}")

    length = minutes(current.end_time) - minutes(current.start_time)
    if op.op == "retime":
        if op.start is None and op.end is None and op.minutes is None:
            raise Problem(f"Say what time {current.name} should start (start, HH:MM) or how long it lasts (end or "
                          f"minutes). {OP_SHAPES}")
        start = op.start or current.start_time
        new_length = _length(op, current.name, start, length)
        if (start, new_length) == (current.start_time, length):
            raise Problem(f"That leaves {current.name} as it is (day {day_number_of(plan, i)}, "
                          f"{current.start_time}-{current.end_time}).")
        saved = list(plan.visits[i])
        plan.remove(i, current)
        try:
            placed = plan.place(i, current, start, new_length)
        except Problem:
            plan.visits[i] = saved
            raise
        verb = "Move" if start != current.start_time else "Change"
        return f"{verb} {current.name} on day {day_number_of(plan, i)} to {placed.start_time}-{placed.end_time}"
    # move
    target = plan.day_at(op.day) if op.day is not None else i
    if target == i and op.start is None and (op.end is not None or op.minutes is not None):
        return await _run_op(ctx, plan, op.model_copy(update={"op": "retime"}), places)  # a new length, same day
    if target == i and op.start is None:  # the first free slot could be earlier than "a bit later"
        raise Problem(f"Say what time {current.name} should start on day {day_number_of(plan, i)} (start, HH:MM); it's at "
                      f"{current.start_time} now. {OP_SHAPES}")
    length = _length(op, current.name, op.start, length)
    saved = [list(v) for v in plan.visits]
    plan.remove(i, current)
    try:
        placed = plan.place(target, current, op.start, length)
    except Problem:
        plan.visits = saved
        raise
    if target == i and (placed.start_time, placed.end_time) == (current.start_time, current.end_time):
        raise Problem(f"That leaves {current.name} where it is (day {day_number_of(plan, i)}, {current.start_time}). "
                      "Give the day or time it should move to.")
    if target == i:
        return f"Move {current.name} on day {day_number_of(plan, i)} to {placed.start_time}-{placed.end_time}"
    return (f"Move {current.name} from day {day_number_of(plan, i)} to day {day_number_of(plan, target)}, "
            f"{placed.start_time}-{placed.end_time}")


def _day_lines(days: Sequence[Day], numbers: set[int]) -> dict[str, list[str]]:
    return {f"day {d.day_index + 1}": [f"{a.start_time}-{a.end_time} {a.name}" for a in d.activities]
            for d in days if d.day_index + 1 in numbers}


async def propose(ctx: ToolContext, ops: Sequence[PlanOp], relaxing: Optional[int] = None,
                  line: Optional[str] = None) -> Mapping[str, object]:
    """Apply `ops` to the draft's days, check the result, and add it to the draft (or say what's wrong)."""
    snapshot = _snapshot(ctx)
    if (missing := no_plan(snapshot)) is not None:
        return missing
    config = ctx.recommender_config()
    places = await ctx.places()
    stored = await ctx.stored_places()
    forecasts = await ctx.forecasts()
    # Everything below is synchronous: two edit calls in one round can't interleave on the draft.
    draft = ctx.change_draft
    if draft.trip_changes is not None:
        return {"ok": False, "problems": [MIXED], "note": "Nothing was proposed."}
    plan = Plan(draft.current_days(snapshot.days), config)
    lines: list[str] = []
    try:
        for op in ops:
            lines.append(await _run_op(ctx, plan, op, places))
    except Problem as exc:
        return {"ok": False, "problems": [str(exc)], "note": "Nothing was proposed. Fix this and call again."}
    candidate = [day.model_copy(update={"activities": acts}) for day, acts in zip(plan.days, plan.visits)]
    try:
        edited, _ = apply_plan_edits(list(snapshot.days), [*stored, *draft.new_places.values()],
                                     plan_edit_from(candidate), config, check_hours=False,
                                     extra_pinned=draft.proposed_pins())
    except PlanEditInvalid as exc:
        return {"ok": False, "problems": [exc.message or "That edit can't be saved."],
                "note": "Nothing was proposed. Fix this and call again."}
    except ValidationError as exc:
        # A stop already saved on the trip breaks the plan's own rules (one that ends as it starts, from a plan
        # made before lodging was kept out of stops): no edit can be saved until it's gone, whatever is asked.
        problem = str(exc.errors()[0].get("msg", "")).removeprefix("Value error, ") if exc.errors() else str(exc)
        return {"ok": False, "problems": [f"The saved itinerary itself can't be edited: {problem}."],
                "note": ("Nothing was proposed, and calling again won't help. Tell the traveler that stop is saved "
                         "on the trip with no time, so the trip can't be changed until it's fixed.")}
    if not build_preview(snapshot.days, edited).days:
        return {"ok": False, "problems": ["These edits leave the itinerary as it is."],
                "note": "Nothing was proposed."}
    relaxing_date: Optional[date] = None
    if relaxing is not None:
        relaxing_date = plan.days[plan.day_at(relaxing)].date
    live = live_costs(snapshot.trip)  # the trip's flights, hotels and rooms, priced as the trip page prices them
    verdict = verify_plan(snapshot.days, edited, relaxing_date, latest=snapshot.latest, forecasts=forecasts,
                          live=live)
    if verdict.problems:
        return {"ok": False, "problems": verdict.problems,
                "note": "Nothing was proposed. Revise the edit and call again."}
    alternatives = find_alternatives(before=snapshot.days, proposed=edited, conflicts=verdict.conflicts,
                                     stored=[*stored, *draft.new_places.values()], places=places,
                                     booked=draft.booked, config=config, latest=snapshot.latest, forecasts=forecasts,
                                     live=live)
    draft.propose_days(edited, [line] if line else lines, verdict.warnings, plan.notes,
                       conflicts=[conflict_view(c) for c in verdict.conflicts], alternatives=alternatives)
    changed = {diff.day_number for diff in build_preview(snapshot.days, edited).days}
    out: dict[str, object] = {"ok": True, "change_log": draft.summary, "proposed_days": _day_lines(edited, changed),
                              "next": NEXT}
    if draft.warnings:
        out["warnings"] = draft.warnings
        out["next"] = f"{NEXT} {WARNED}"
    if alternatives:
        out["alternatives"] = [a.label for a in alternatives]
        out["next"] = f"{out['next']} {ALTERNATIVES}"
    return out


class ProposePlanChange(Tool[PlanChangeArgs]):
    name = "propose_plan_change"
    description = ("Propose itinerary edits for the traveler to approve: remove, add (a trip place from "
                   "get_suggestions/places_near), replace (swap into the same slot), move to another day, retime "
                   "(a new start, or a new length with end or minutes), book (a reservation or ticket at its booked "
                   "day and time, by the venue's name: it finds the place on the trip itself, no search first). Stops after a visit are pushed later to make room. "
                   "Does what's asked even past the trip's pace or must-visits; closed hours and tight or long "
                   "travel come back as warnings, and only edits that can't be made come back as problems. "
                   'E.g. {"ops":[{"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}]}')
    args_model = PlanChangeArgs
    read_only = False

    def label(self, args: PlanChangeArgs) -> str:
        return "Drafting the change"

    async def run(self, args: PlanChangeArgs, ctx: ToolContext) -> Mapping[str, object]:
        return await propose(ctx, args.ops)


def _least_fitting(visits: Sequence[Activity], how_many: int) -> list[str]:
    """The activities a more relaxed day drops when the traveler didn't say which: never a must-visit or a meal; the
    ones that fit the trip least first, and of those, the one furthest from the rest of the day (the longest detour).
    Done in code so it takes one tool call, by the rules the model used to be given to choose."""
    candidates = [a for a in visits if counts_toward_pace(a) and not a.must_visit]

    def detour(activity: Activity) -> float:
        others = [o for o in visits if o is not activity and o.location and activity.location]
        if not others or not activity.location:
            return 0.0
        return min(abs(o.location.lat - activity.location.lat) + abs(o.location.lng - activity.location.lng)
                   for o in others)

    ranked = sorted(candidates, key=lambda a: (a.score if a.score is not None else 0.0, -detour(a)))
    return [a.place_id or a.name for a in ranked[:max(how_many, 1)]]


class RelaxDayArgs(BaseModel):
    day: int = Field(ge=1)
    drop: list[str] = Field(default_factory=list, max_length=6,
                            description="The stops the traveler named (names or place_ids). Empty: the tool picks.")


class RelaxDay(Tool[RelaxDayArgs]):
    name = "relax_day"
    description = ("Make a day more relaxed, in one call (it keeps must-visits). With just day it drops the stops that "
                   "fit the trip least (never must-visits, not meals); with drop, exactly the stops the traveler "
                   "named.")
    args_model = RelaxDayArgs
    read_only = False

    def label(self, args: RelaxDayArgs) -> str:
        return f"Lightening day {args.day}"

    async def run(self, args: RelaxDayArgs, ctx: ToolContext) -> Mapping[str, object]:
        snapshot = _snapshot(ctx)
        if (missing := no_plan(snapshot)) is not None:
            return missing
        config = ctx.recommender_config()
        plan = Plan(ctx.change_draft.current_days(snapshot.days), config)
        try:
            i = plan.day_at(args.day)
        except Problem as exc:
            return {"ok": False, "problems": [str(exc)]}
        visits = plan.visits[i]
        if not any(is_stop(a) for a in visits):
            return {"ok": False, "note": f"Day {args.day} has no stops to drop. Offer to start it later or give "
                                         "its visits more time instead."}
        count = sum(counts_toward_pace(a) for a in visits)
        relaxed = pace_limit(config, "relaxed")
        suggest_keep = max(count - 2, min(relaxed, count - 1), 0)
        drop = list(args.drop) or _least_fitting(visits, count - suggest_keep)
        if not drop:
            return {"ok": False, "problems": [
                f"Every activity on day {args.day} is a must-visit, so a more relaxed day can't drop one. Offer to "
                "start the day later or give its visits more time instead (propose_plan_change retime)."]}
        names: list[str] = []
        ops: list[PlanOp] = []
        for ref in drop:
            try:
                _, activity = plan.find(ref, on_day=args.day)
            except Problem as exc:
                return {"ok": False, "problems": [str(exc)]}
            if activity.must_visit:  # relaxing a day keeps the trip's must-visits (Story 9)
                return {"ok": False, "problems": [
                    f"{activity.name} is a must-visit, so a more relaxed day keeps it; drop another stop. If the "
                    "traveler asked for it to go by name, remove it with propose_plan_change instead."]}
            names.append(activity.name)
            ops.append(PlanOp(op="remove", stop=activity.place_id or activity.name))
        line = f"Make day {args.day} more relaxed: drop {', '.join(names)}"
        return await propose(ctx, ops, relaxing=args.day, line=line)
