"""Edit tools for the itinerary: remove, add, swap, move or retime visits, and make a day more relaxed.

Each call does what the traveler asked as closely as it can: their pace, must-visits and usual day are defaults,
not limits. It works out the new days, checks them the way saving a hand edit would (apply_plan_edits, run without
saving; opening hours aside) and for what would get in the way on the day (changes/verify.py), and adds them to the
turn's change draft. A closed place or a tight connection is a warning that goes on the card; only an edit that
can't be made at all (a place the trip doesn't have, no free time left in a day) comes back to the model to revise.
Nothing is written to the trip: the traveler sees the draft as a preview card and applies or discards it.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from datetime import date
from typing import Literal, Optional, Union

from pydantic import AliasChoices, BaseModel, ConfigDict, Field

from app.errors import PlanEditInvalid
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.edits import activity_from_recommendation, apply_plan_edits
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas import Activity, Day, Recommendation
from trip_assistant.changes.draft import MIXED, build_preview, plan_edit_from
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
# Shown when an op is missing what it needs, so the model's next call has the right shape.
OP_SHAPES = ('Each op looks like {"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}, '
             '{"op":"remove","stop":"..."}, {"op":"add","new_place":"...","day":2}, '
             '{"op":"move","stop":"...","day":3,"start":"14:00"} or {"op":"retime","stop":"...","start":"15:00"}.')
NEXT = ("The traveler now sees this change as a card under your answer, with its steps and an Apply button; nothing "
        "has changed yet. Answer with a short comment (why this option, alternatives in a line); word it as a "
        "suggestion (\"I'd swap X for Y: ...\"), never as done; don't repeat the steps or ask them to approve.")
WARNED = ("The card also shows these warnings. Mention each in a short line, and if an easy fix keeps what they asked "
          "for (a later start, a day it's open), offer it as an alternative; don't refuse or water down the change.")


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

    def day_at(self, number: int) -> int:
        for i, day in enumerate(self.days):
            if day.day_index + 1 == number:
                return i
        raise Problem(f"This trip has no day {number}; it has days {[d.day_index + 1 for d in self.days]}.")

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
        self.visits[i] = sorted([*self.visits[i], activity], key=lambda a: a.start_time)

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

    def first_slot(self, i: int, visit: Activity, length: int) -> int:
        """The earliest start from 09:00 on day i where `visit` fits, trying right after each stop and then every
        half hour: while it's open within the waking day if it can be, else while it's open later in the evening,
        else whenever the day has room (the closure is then a warning on the card)."""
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
        day = self.days[i]
        raise Problem(f"Day {day.day_index + 1} has no free {length} min between 09:00 and midnight for "
                      f"{visit.name}. Give it a start time, move or drop another stop to make room, or pick another "
                      "day.")

    def place(self, i: int, visit: Activity, start: Optional[str], length: int) -> Activity:
        begin = minutes(start) if start else self.first_slot(i, visit, length)
        end = min(begin + length, LAST_END)
        if end <= begin:
            raise Problem(f"{visit.name} can't start at {start}: it would run past midnight.")
        placed = visit.model_copy(update={"start_time": _clock(begin), "end_time": _clock(end)})
        self.put(i, placed)
        return placed


# One edit. The names models reach for when they don't read the schema closely ("type", "remove", "add") are accepted
# too (seen in evals, 2026-10-30), so a call isn't refused over wording. (No docstring: it would be sent to the model.)
class PlanOp(BaseModel):
    model_config = ConfigDict(populate_by_name=True)

    op: Literal["remove", "add", "replace", "move", "retime"] = Field(
        validation_alias=AliasChoices("op", "type", "action"))
    stop: Optional[str] = Field(default=None, max_length=512,
                                validation_alias=AliasChoices("stop", "place", "remove", "target", "from_place",
                                                              "from", "old_place", "current_place"),
                                description="The planned stop to remove, replace, move or retime (name or place_id).")
    new_place: Optional[str] = Field(default=None, max_length=512,
                                     validation_alias=AliasChoices("new_place", "add", "with", "replacement",
                                                                   "to_place", "to", "replace_with"),
                                     description="add/replace: the place to put in (name or place_id).")
    day: Optional[int] = Field(default=None, ge=1, description="add/move: the day it goes on.")
    start: Optional[str] = Field(default=None, pattern=HHMM,
                                 description="add/move/retime: HH:MM; else the first free slot.")


class PlanChangeArgs(BaseModel):
    ops: list[PlanOp] = Field(min_length=1, max_length=MAX_OPS)


async def _new_visit(ctx: ToolContext, plan: Plan, ref: str, places: Sequence[Recommendation]) -> Activity:
    """A place to put into the plan: one of the trip's scored places (or a stop already planned that this draft
    removed), never anything else."""
    wanted = _plain(ref)
    matches: list[Union[Recommendation, Activity]] = [r for r in places if r.place_id == ref] or [
        r for r in places if _plain(r.name) == wanted] or [r for r in places if wanted and wanted in _plain(r.name)]
    if not matches:  # a stop the stored plan has: it can be put back
        snapshot = _snapshot(ctx)
        stored = [a for d in snapshot.days for a in d.activities if a.place_id]
        matches = [a for a in stored if a.place_id == ref or _plain(a.name) == wanted]
    unique = list({m.place_id: m for m in matches}.values())
    if not unique:
        raise Problem(f"'{ref}' isn't one of this trip's places. Pick one from get_suggestions or places_near.")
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


def _day(plan: Plan, i: int) -> int:
    return plan.days[i].day_index + 1


async def _run_op(ctx: ToolContext, plan: Plan, op: PlanOp, places: Sequence[Recommendation]) -> str:
    config = plan.config
    if op.op == "add":
        ref = op.new_place or op.stop
        if not ref:
            raise Problem(f"Say which place to add (new_place). {OP_SHAPES}")
        if op.day is None:
            raise Problem(f"Say which day to add {ref} to. {OP_SHAPES}")
        i = plan.day_at(op.day)
        visit = await _new_visit(ctx, plan, ref, places)
        placed = plan.place(i, visit, op.start, _duration(visit, config))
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
        if op.start is None:
            raise Problem(f"Say what time {current.name} should start (start, HH:MM). {OP_SHAPES}")
        plan.remove(i, current)
        placed = plan.place(i, current, op.start, length)
        return f"Move {current.name} on day {_day(plan, i)} to {placed.start_time}-{placed.end_time}"
    # move
    target = plan.day_at(op.day) if op.day is not None else i
    if target == i and op.start is None:  # the first free slot could be earlier than "a bit later"
        raise Problem(f"Say what time {current.name} should start on day {_day(plan, i)} (start, HH:MM); it's at "
                      f"{current.start_time} now. {OP_SHAPES}")
    plan.remove(i, current)
    try:
        placed = plan.place(target, current, op.start, length)
    except Problem:
        plan.put(i, current)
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
        edited, _ = apply_plan_edits(list(snapshot.days), list(places), plan_edit_from(candidate), config,
                                     check_hours=False)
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
    draft.propose_days(edited, [line] if line else lines, verdict.warnings)
    changed = {diff.day_number for diff in build_preview(snapshot.days, edited).days}
    out: dict[str, object] = {"ok": True, "change_log": draft.summary, "proposed_days": _day_lines(edited, changed),
                              "next": NEXT}
    if verdict.warnings:
        out["warnings"] = verdict.warnings
        out["next"] = f"{NEXT} {WARNED}"
    return out


class ProposePlanChange(Tool[PlanChangeArgs]):
    name = "propose_plan_change"
    description = ("Propose itinerary edits for the traveler to approve: remove, add (a trip place from "
                   "get_suggestions/places_near), replace (swap into the same slot), move to another day, retime. "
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
    description = ("Make a day more relaxed. Call with just day to get its stops and a suggested number to keep, "
                   "choose which to drop (exactly the ones the traveler named, if they did), then call again with "
                   "drop to propose it.")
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
                           "avoid_dropping": "must-visit" if a.must_visit else "meal" if not counts_toward_pace(a)
                           else None,
                           "fit": fit_word(a.score) if a.score is not None else None}
                          for a in visits],
                "activities_now": count,
                "suggest_keep": suggest_keep,
                "rules": "If the traveler named what to drop, drop exactly that, whatever it is. Otherwise drop "
                         "activities until about suggest_keep remain, preferring the lowest fit and stops far from "
                         "the rest of the day, and keep avoid_dropping stops. Then call relax_day with drop.",
            }
        names: list[str] = []
        ops: list[PlanOp] = []
        for ref in args.drop:
            try:
                _, activity = plan.find(ref, on_day=args.day)
            except Problem as exc:
                return {"ok": False, "problems": [str(exc)]}
            names.append(activity.name)
            ops.append(PlanOp(op="remove", stop=activity.place_id or activity.name))
        line = f"Make day {args.day} more relaxed: drop {', '.join(names)}"
        return await propose(ctx, ops, relaxing=args.day, line=line)
