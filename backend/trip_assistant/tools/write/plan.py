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

from pydantic import AliasChoices, BaseModel, ConfigDict, Field, field_validator, model_validator

from app.errors import PlacesUnavailable, PlanEditInvalid
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.edits import activity_from_recommendation, apply_plan_edits
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.changes.draft import MIXED, build_preview, plan_edit_from
from trip_assistant.changes.models import PlaceRef
from trip_assistant.changes.verify import counts_toward_pace, is_stop, pace_limit, verify_plan
from trip_assistant.context.hours import is_open_at, minutes, periods_for
from trip_assistant.tools.read.itinerary import _plain, _snapshot, no_plan
from trip_assistant.tools.read.suggestions import fit_word
from trip_assistant.tools.registry import Tool, ToolContext

HHMM = r"^([01]\d|2[0-3]):[0-5]\d$"
MAX_OPS = 8
FIRST_START = 9 * 60  # an added visit is placed no earlier than 09:00 unless a start is given
LAST_END = 23 * 60 + 59
STEP_MIN = 30
MIN_SQUEEZED = 15  # a visit pushed against midnight keeps at least this long, or the edit can't be made
# Shown when an op is missing what it needs, so the model's next call has the right shape.
OP_SHAPES = ('Each op looks like {"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}, '
             '{"op":"remove","stop":"..."}, {"op":"add","new_place":"...","day":2}, '
             '{"op":"move","stop":"...","day":3,"start":"14:00"}, {"op":"retime","stop":"...","start":"15:00"} or '
             '{"op":"retime","stop":"...","minutes":180}, or {"op":"book","new_place":"...","day":2,"start":"19:30",'
             '"end":"21:00"} for a reservation or ticket at its booked time (add/move/retime/book take "end" or '
             '"minutes" for how long).')
NOT_FOUND = ("'{ref}' isn't one of this trip's places. Pick one from get_suggestions or places_near; for a place the "
             "trip's data doesn't have, find it with search_places and propose it as a must-visit with "
             "propose_trip_change (applying plans the itinerary again with it in).")
NEXT = ("The traveler now sees this change as a card under your answer, with its steps and an Apply button; nothing "
        "has changed yet. Answer with a short comment (why this option, alternatives in a line); word it as a "
        "suggestion (\"I'd swap X for Y: ...\"), never as done; don't repeat the steps or ask them to approve.")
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


class Problem(Exception):
    """An edit that can't be made as asked; the message goes back to the model."""


def _clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _point(activity: Activity) -> Optional[LatLng]:
    return LatLng(activity.location.lat, activity.location.lng) if activity.location else None


def _travel(a: Activity, b: Activity, config: RecommenderConfig) -> int:
    here, there = _point(a), _point(b)
    return travel_minutes(here, there, config) if here and there else 0


def _duration(activity: Activity, config: RecommenderConfig) -> int:
    category = config.categories.get(activity.category)
    return category.duration_min if category and category.duration_min else config.default_category_duration_min


class Plan:
    """The days being edited, as mutable lists of visits."""

    def __init__(self, days: Sequence[Day], config: RecommenderConfig) -> None:
        self.days = list(days)
        self.visits = [list(d.activities) for d in days]
        self.config = config
        self.notes: list[str] = []  # warnings the edits themselves run into (a visit cut short, an excluded place)

    def day_at(self, number: int) -> int:
        for i, day in enumerate(self.days):
            if day.day_index + 1 == number:
                return i
        raise Problem(f"This trip has no day {number}; it has days {[d.day_index + 1 for d in self.days]}.")

    def day_on(self, on: date) -> int:
        """The day number of a date of the trip."""
        for day in self.days:
            if day.date == on:
                return day.day_index + 1
        raise Problem(f"{on.isoformat()} isn't a day of this trip; it runs {self.days[0].date.isoformat()} to "
                      f"{self.days[-1].date.isoformat()}.")

    def find(self, ref: str, on_day: Optional[int] = None) -> tuple[int, Activity]:
        """A planned visit by place_id or name (exact, then partial), optionally only on one day."""
        indices = [self.day_at(on_day)] if on_day else range(len(self.days))
        found = [(i, a) for i in indices for a in self.visits[i] if a.place_id == ref]
        if not found:
            wanted = _plain(ref)
            found = [(i, a) for i in indices for a in self.visits[i] if _plain(a.name) == wanted] or [
                (i, a) for i in indices for a in self.visits[i] if wanted and wanted in _plain(a.name)]
        if len(found) == 1:
            return found[0]
        where = f" on day {on_day}" if on_day else ""
        if not found:
            raise Problem(f"No stop called '{ref}' is in the itinerary{where}. Check it with find_in_itinerary.")
        names = ", ".join(f"{a.name} (day {self.days[i].day_index + 1}, place_id {a.place_id})" for i, a in found[:5])
        raise Problem(f"Several stops match '{ref}'{where}: {names}. Use the place_id.")

    def is_planned(self, place_id: Optional[str]) -> bool:
        return bool(place_id) and any(a.place_id == place_id for day in self.visits for a in day)

    def remove(self, i: int, activity: Activity) -> None:
        self.visits[i] = [a for a in self.visits[i] if a is not activity]

    def put(self, i: int, activity: Activity) -> None:
        """Into day i in time order; ahead of a visit that starts at the same time, which then gets pushed later."""
        self.visits[i] = sorted([*self.visits[i], activity], key=lambda a: (a.start_time, a is not activity))

    def settle(self, i: int, anchor: Activity) -> list[str]:
        """Push the visits after `anchor` on day i later where they'd start before there's time to get to them, as
        the trip page does (nothing is pulled earlier, so free time stays). One pushed against midnight is cut short
        to end at 23:59; those names come back. Raises Problem when one can't fit before midnight at all."""
        visits = self.visits[i]
        squeezed: list[str] = []
        at = next(k for k, a in enumerate(visits) if a is anchor)
        for k in range(at + 1, len(visits)):
            before, visit = visits[k - 1], visits[k]
            earliest = minutes(before.end_time) + _travel(before, visit, self.config)
            start = minutes(visit.start_time)
            if start >= earliest:
                break
            end = earliest + minutes(visit.end_time) - start
            if end > LAST_END:
                end = LAST_END
                if end - earliest < MIN_SQUEEZED:
                    raise Problem(f"Day {_day(self, i)} runs out before midnight: pushing the stops after "
                                  f"{anchor.name} later leaves no time for {visit.name}. Drop or move a stop on day "
                                  f"{_day(self, i)}, or put {anchor.name} on another day.")
                squeezed.append(visit.name)
            visits[k] = visit.model_copy(update={"start_time": _clock(earliest), "end_time": _clock(end)})
        return squeezed

    def fits(self, i: int, visit: Activity, start: int, end: int, *, latest: int, mind_hours: bool) -> bool:
        """`visit` at start..end on day i ends by `latest`, leaves time to get there and on to the next stop, and
        (with `mind_hours`) it's open then (unknown hours count as open, as the planner treats them)."""
        if end > latest:
            return False
        for other in self.visits[i]:
            o_start, o_end = minutes(other.start_time), minutes(other.end_time)
            if o_end <= start:
                if start < o_end + _travel(other, visit, self.config):
                    return False
            elif o_start >= end:
                if o_start < end + _travel(visit, other, self.config):
                    return False
            else:
                return False
        if not mind_hours:
            return True
        periods = periods_for(visit.opening_hours)
        return is_open_at(periods, self.days[i].date, _clock(start), _clock(end)) is not False

    def first_slot(self, i: int, visit: Activity, length: int) -> Optional[int]:
        """The earliest start from 09:00 on day i where `visit` fits without moving anything, trying right after
        each stop and then every half hour: while it's open within the waking day if it can be, else while it's
        open later in the evening, else whenever the day has room (the closure is then a warning on the card)."""
        buffer = self.config.day.buffer_min
        starts = {FIRST_START + k * STEP_MIN for k in range((LAST_END - FIRST_START) // STEP_MIN)}
        for other in self.visits[i]:
            starts.add(minutes(other.end_time) + _travel(other, visit, self.config) + buffer)
        ordered = sorted(s for s in starts if s >= FIRST_START)
        waking = min(LAST_END, self.config.day.sleep)
        for latest, mind_hours in ((waking, True), (LAST_END, True), (waking, False), (LAST_END, False)):
            for start in ordered:
                if self.fits(i, visit, start, start + length, latest=latest, mind_hours=mind_hours):
                    return start
        return None

    def _pushing_in(self, i: int, visit: Activity, length: int) -> int:
        """A day with no free slot: the start that puts `visit` right after a stop (the latest one first, so the
        fewest visits move) and pushes the rest later: while it's open and nothing is cut short if it can be."""
        buffer = self.config.day.buffer_min
        starts = [minutes(o.end_time) + _travel(o, visit, self.config) + buffer for o in reversed(self.visits[i])]
        starts = [s for s in [*starts, FIRST_START] if s + length <= LAST_END]
        periods = periods_for(visit.opening_hours)
        saved = list(self.visits[i])
        for mind_hours, allow_squeeze in ((True, False), (False, False), (True, True), (False, True)):
            for start in starts:
                if mind_hours and is_open_at(periods, self.days[i].date, _clock(start),
                                             _clock(start + length)) is False:
                    continue
                trial = visit.model_copy(update={"start_time": _clock(start), "end_time": _clock(start + length)})
                self.put(i, trial)
                try:
                    squeezed = self.settle(i, trial)
                except Problem:
                    squeezed = None
                self.visits[i] = list(saved)
                if squeezed is not None and (allow_squeeze or not squeezed):
                    return start
        raise Problem(f"Day {_day(self, i)} runs out before midnight even with its other stops pushed later, so "
                      f"{visit.name} ({length} min) doesn't fit. Drop or move a stop on day {_day(self, i)}, make "
                      "it shorter (minutes), or pick another day.")

    def place(self, i: int, visit: Activity, start: Optional[str], length: int) -> Activity:
        """`visit` on day i at `start` (else the first free slot, else pushed in), the visits after it pushed later
        if they'd overlap."""
        if start:
            begin = minutes(start)
        else:
            free = self.first_slot(i, visit, length)
            begin = free if free is not None else self._pushing_in(i, visit, length)
        end = min(begin + length, LAST_END)
        if end <= begin:
            raise Problem(f"{visit.name} can't start at {start}: it would run past midnight.")
        placed = visit.model_copy(update={"start_time": _clock(begin), "end_time": _clock(end)})
        self.put(i, placed)
        for name in self.settle(i, placed):
            self.notes.append(f"{name} on day {_day(self, i)} is cut short to end at 23:59 to fit the stops "
                              "pushed ahead of it.")
        return placed


# One edit. The names models reach for when they don't read the schema closely ("type", "remove", "add") are accepted
# too (seen in evals, 2026-10-30), so a call isn't refused over wording; so are a date for the day, "time" for the
# start and "1h45m" for a length, as a booking is written (2026-11-02). (No docstring: it would be sent to the model.)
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
                                                                   "to_place", "to", "replace_with"),
                                     description="add/replace/book: the place to put in (name or place_id).")
    day: Optional[int] = Field(default=None, ge=1, description="add/move/book: the day it goes on.")
    on_date: Optional[date] = Field(default=None, validation_alias=AliasChoices("on_date", "date"),
                                    description="add/move/book: the date it goes on, instead of day.")
    start: Optional[str] = Field(default=None, pattern=HHMM,
                                 validation_alias=AliasChoices("start", "time", "start_time", "at"),
                                 description="add/move/retime: HH:MM; else the first free slot. book: required.")
    end: Optional[str] = Field(default=None, pattern=HHMM, validation_alias=AliasChoices("end", "end_time", "until"),
                               description="add/move/retime/book: HH:MM it ends (with start; retime keeps its start).")
    minutes: Optional[int] = Field(default=None, ge=5, le=LAST_END,
                                   validation_alias=AliasChoices("minutes", "duration", "duration_min", "length"),
                                   description="add/move/retime/book: how long it lasts, instead of end.")

    @model_validator(mode="before")
    @classmethod
    def _split_range(cls, data: object) -> object:
        """A time written as a range ("time": "19:30-21:00") is a start and an end."""
        if not isinstance(data, dict):
            return data
        for key in ("start", "time", "start_time", "at", "slot"):
            match = _RANGE.match(data[key]) if isinstance(data.get(key), str) else None
            if match:
                return {**{k: v for k, v in data.items() if k not in ("start", "time", "start_time", "at", "slot")},
                        "start": match.group(1), "end": data.get("end") or data.get("end_time") or match.group(2)}
        return data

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
        raise Problem(f"{found.name} is already in the itinerary (day {_day(plan, day)}, {planned.start_time}). To "
                      f'put it on another day or time, move it: {{"op":"move","stop":"{found.name}","day":N}}.')
    if isinstance(found, Recommendation):
        if found.category == "lodging":
            raise Problem(f"{found.name} is lodging, not a stop to schedule.")
        return activity_from_recommendation(found, plan.config)
    return found


async def _booked_visit(ctx: ToolContext, plan: Plan, ref: str) -> Activity:
    """The place a booking is at: one of the trip's (by place_id or exact name), else one search_places finds on the
    trip (found this turn, or searched here), loaded as a new place for the trip (changes/booking.py)."""
    wanted = _plain(ref)
    stored = await ctx.stored_places()
    known = [r for r in stored if r.place_id == ref] or [r for r in stored if _plain(r.name) == wanted]
    if len(known) == 1:
        if known[0].category == "lodging":
            raise Problem(f"{known[0].name} is lodging, not a stop to schedule.")
        return activity_from_recommendation(known[0], plan.config)
    found = [p for p in ctx.searched.values() if p.place_id == ref or _plain(p.name) == wanted]
    if not found and ctx.search_places is not None:
        try:
            on_trip, off_trip = await ctx.search_places(_snapshot(ctx).trip, ref)
        except PlacesUnavailable:
            raise Problem("Place search isn't available right now, so a place the trip's data doesn't have can't "
                          "be booked. Try again in a moment.") from None
        for place in on_trip:
            ctx.searched[place.place_id] = PlaceRef(place_id=place.place_id, name=place.name)
        found = [p for p in on_trip if _plain(p.name) == wanted] or (on_trip if len(on_trip) == 1 else [])
        if not on_trip and off_trip:
            raise Problem(f"{off_trip[0].name} isn't on this trip: {off_trip[0].reason}.")
        if len(found) != 1 and on_trip:
            names = ", ".join(f"{p.name} ({p.address or p.place_id}, place_id {p.place_id})" for p in on_trip[:5])
            raise Problem(f"Several places match '{ref}': {names}. Book it by its place_id.")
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


def _day(plan: Plan, i: int) -> int:
    return plan.days[i].day_index + 1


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
        i = plan.day_at(op.day)
        planned = _planned(plan, ref, places)
        if planned is not None:  # already on the itinerary: booking it means moving it to the booked time
            same_day = plan.find(planned)[0] == i
            return await _run_op(ctx, plan, op.model_copy(update={
                "op": "retime" if same_day else "move", "stop": planned, "new_place": None,
                "day": None if same_day else op.day}), places)
        visit = await _booked_visit(ctx, plan, ref)
        placed = plan.place(i, visit, op.start, _length(op, visit.name, op.start, _duration(visit, config)))
        return f"Book {placed.name} on day {op.day}, {placed.start_time}-{placed.end_time}"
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
        placed = plan.place(i, visit, op.start, _length(op, visit.name, op.start, _duration(visit, config)))
        return f"Add {placed.name} to day {op.day}, {placed.start_time}-{placed.end_time}"

    if not op.stop:
        raise Problem(f"Say which planned stop to {op.op} (stop). {OP_SHAPES}")
    i, current = plan.find(op.stop)
    if op.op == "remove":
        plan.remove(i, current)
        return f"Remove {current.name} from day {_day(plan, i)}"
    if op.op == "replace":
        if not op.new_place:
            raise Problem(f"Say which place should replace {current.name} (new_place). {OP_SHAPES}")
        visit = await _new_visit(ctx, plan, op.new_place, places)
        plan.remove(i, current)
        # Into the same slot even if it's closed then or a stretch to reach: verify_plan warns about either.
        plan.put(i, visit.model_copy(update={"start_time": current.start_time, "end_time": current.end_time}))
        return (f"Swap {current.name} for {visit.name} on day {_day(plan, i)}, "
                f"{current.start_time}-{current.end_time}")

    length = minutes(current.end_time) - minutes(current.start_time)
    if op.op == "retime":
        if op.start is None and op.end is None and op.minutes is None:
            raise Problem(f"Say what time {current.name} should start (start, HH:MM) or how long it lasts (end or "
                          f"minutes). {OP_SHAPES}")
        start = op.start or current.start_time
        new_length = _length(op, current.name, start, length)
        if (start, new_length) == (current.start_time, length):
            raise Problem(f"That leaves {current.name} as it is (day {_day(plan, i)}, "
                          f"{current.start_time}-{current.end_time}).")
        saved = list(plan.visits[i])
        plan.remove(i, current)
        try:
            placed = plan.place(i, current, start, new_length)
        except Problem:
            plan.visits[i] = saved
            raise
        verb = "Move" if start != current.start_time else "Change"
        return f"{verb} {current.name} on day {_day(plan, i)} to {placed.start_time}-{placed.end_time}"
    # move
    target = plan.day_at(op.day) if op.day is not None else i
    if target == i and op.start is None and (op.end is not None or op.minutes is not None):
        return await _run_op(ctx, plan, op.model_copy(update={"op": "retime"}), places)  # a new length, same day
    if target == i and op.start is None:  # the first free slot could be earlier than "a bit later"
        raise Problem(f"Say what time {current.name} should start on day {_day(plan, i)} (start, HH:MM); it's at "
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
        raise Problem(f"That leaves {current.name} where it is (day {_day(plan, i)}, {current.start_time}). "
                      "Give the day or time it should move to.")
    return (f"Move {current.name} from day {_day(plan, i)} to day {_day(plan, target)}, "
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
                                     plan_edit_from(candidate), config, check_hours=False)
    except PlanEditInvalid as exc:
        return {"ok": False, "problems": [exc.message or "That edit can't be saved."],
                "note": "Nothing was proposed. Fix this and call again."}
    if not build_preview(snapshot.days, edited).days:
        return {"ok": False, "problems": ["These edits leave the itinerary as it is."],
                "note": "Nothing was proposed."}
    relaxing_date: Optional[date] = None
    if relaxing is not None:
        relaxing_date = plan.days[plan.day_at(relaxing)].date
    verdict = verify_plan(snapshot.days, edited, relaxing_date)
    if verdict.problems:
        return {"ok": False, "problems": verdict.problems,
                "note": "Nothing was proposed. Revise the edit and call again."}
    draft.propose_days(edited, [line] if line else lines, verdict.warnings, plan.notes)
    changed = {diff.day_number for diff in build_preview(snapshot.days, edited).days}
    out: dict[str, object] = {"ok": True, "change_log": draft.summary, "proposed_days": _day_lines(edited, changed),
                              "next": NEXT}
    if draft.warnings:
        out["warnings"] = draft.warnings
        out["next"] = f"{NEXT} {WARNED}"
    return out


class ProposePlanChange(Tool[PlanChangeArgs]):
    name = "propose_plan_change"
    description = ("Propose itinerary edits for the traveler to approve: remove, add (a trip place from "
                   "get_suggestions/places_near), replace (swap into the same slot), move to another day, retime "
                   "(a new start, or a new length with end or minutes), book (a reservation or ticket at its booked "
                   "day and time, at any place on the trip). Stops after a visit are pushed later to make room. "
                   "Does what's asked even past the trip's pace or must-visits; closed hours and tight or long "
                   "travel come back as warnings, and only edits that can't be made come back as problems. "
                   'E.g. {"ops":[{"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}]}')
    args_model = PlanChangeArgs
    read_only = False

    def label(self, args: PlanChangeArgs) -> str:
        return "Drafting the change"

    async def run(self, args: PlanChangeArgs, ctx: ToolContext) -> Mapping[str, object]:
        return await propose(ctx, args.ops)


class RelaxDayArgs(BaseModel):
    day: int = Field(ge=1)
    drop: list[str] = Field(default_factory=list, max_length=6,
                            description="Stops to drop (names or place_ids). Empty: get the day and the rules first.")


class RelaxDay(Tool[RelaxDayArgs]):
    name = "relax_day"
    description = ("Make a day more relaxed (it keeps must-visits). Call with just day to get its stops and a "
                   "suggested number to keep, choose which to drop (exactly the ones the traveler named, if they "
                   "did), then call again with drop to propose it.")
    args_model = RelaxDayArgs
    read_only = False

    def label(self, args: RelaxDayArgs) -> str:
        return f"Lightening day {args.day}" if args.drop else f"Looking at day {args.day}"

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
        if not args.drop:
            return {
                "day": args.day,
                "stops": [{"place_id": a.place_id, "name": a.name, "start": a.start_time, "end": a.end_time,
                           "category": a.category,
                           "locked": "must-visit" if a.must_visit else None,
                           "avoid_dropping": "meal" if not counts_toward_pace(a) else None,
                           "fit": fit_word(a.score) if a.score is not None else None}
                          for a in visits],
                "activities_now": count,
                "suggest_keep": suggest_keep,
                "rules": "If the traveler named what to drop, drop exactly that. Otherwise drop activities until "
                         "about suggest_keep remain, preferring the lowest fit and stops far from the rest of the "
                         "day, and keep avoid_dropping stops. Locked stops (must-visits) always stay; a must-visit "
                         "the traveler names comes out with propose_plan_change remove. Then call relax_day with "
                         "drop.",
            }
        names: list[str] = []
        ops: list[PlanOp] = []
        for ref in args.drop:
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
