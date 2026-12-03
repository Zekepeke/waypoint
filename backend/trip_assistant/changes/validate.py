"""The proposal check (Story 12): code reads the turn's whole proposal before the traveler sees it.

Rules, each against the plan as stored:
1. Only the days the traveler mentioned change: day numbers ("day 2", "days 2 and 3", "first/last day"), dates
   ("Nov 5", "5 November", "2026-11-05", "11/5") and weekdays ("Friday") read from their message, and the day of a
   stop they name ("the Louvre on day 2" moves it off its own day). A message that names no day falls back to the
   days each step itself named (its day or date, the day of the stop it edits).
2. Pinned items, must-visits and the traveler's own stops stay on their day at their times, unless a step names
   that stop (the traveler asked for it).
3. No two stops in a day overlap.
4. Every stop is one of the trip's places (the pool), a place the traveler named that was booked
   (search_places, changes/booking.py), an event find_events returned this turn, or was already there.
5. A booking (propose_plan_change op "book") is at the time its step gave, and that is a time the message gave
   ("7:30" reads as 07:30 or 19:30), when the message gives one.

What breaks a rule is pinned on the steps (draft.Step) that changed that day; those steps are taken out by building
the proposal again from the others (the same tool calls, run again: no model call). The agent loop
(agent/loop.py) asks the model once to propose a fixed version, then checks again; what's still wrong is left out
and the answer says so in one sentence.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import date
from typing import Optional

from recommendation_system.schemas import Activity, Day
from trip_assistant.changes.draft import ChangeDraft, Step
from trip_assistant.changes.models import visit_key
from trip_assistant.llm.types import ToolCall
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write.plan import PlanOp

CHECK_TOOL = "check_proposal"
CHECK_LABEL = "Checking the proposal"

_MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
_WEEKDAYS = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
_MONTH = r"(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?"
_DAY_LIST = re.compile(r"\bdays?\s+(\d{1,2}(?:\s*(?:,|and|&|-|–|to|through)\s*\d{1,2})*)", re.I)
_MONTH_DAY = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?\b", re.I)
_DAY_MONTH = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+(?:of\s+)?{_MONTH}", re.I)
_ISO = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_SLASH = re.compile(r"\b(\d{1,2})/(\d{1,2})\b")
_DAY_KEYS = ("day", "day_number", "new_day", "to_day", "target_day")
_DATE_KEYS = ("on_date", "date", "new_date")
_STOP_KEYS = ("stop", "place", "remove", "target", "from_place", "from", "old_place", "current_place")


def mentioned_dates(text: str, days: Sequence[Day]) -> set[date]:
    """The trip days a message names, by number, date or weekday."""
    by_number = {d.day_index + 1: d.date for d in days}
    dates = sorted(by_number.values())
    found: set[date] = set()
    for match in _DAY_LIST.finditer(text):
        numbers = [int(n) for n in re.findall(r"\d{1,2}", match.group(1))]
        if re.search(r"-|–|to|through", match.group(1)) and len(numbers) == 2:
            numbers = list(range(numbers[0], numbers[1] + 1))
        found |= {by_number[n] for n in numbers if n in by_number}
    if dates and re.search(r"\bfirst day\b", text, re.I):
        found.add(dates[0])
    if dates and re.search(r"\blast day\b", text, re.I):
        found.add(dates[-1])

    def on(month: int, day: int) -> None:
        found.update(d for d in dates if (d.month, d.day) == (month, day))

    for match in _MONTH_DAY.finditer(text):
        on(_MONTHS.index(match.group(1)[:3].lower()) + 1, int(match.group(2)))
    for match in _DAY_MONTH.finditer(text):
        on(_MONTHS.index(match.group(2)[:3].lower()) + 1, int(match.group(1)))
    for match in _ISO.finditer(text):
        found.update(d for d in dates if d.isoformat() == match.group(0))
    for match in _SLASH.finditer(text):
        on(int(match.group(1)), int(match.group(2)))
    for i, name in enumerate(_WEEKDAYS):
        if re.search(rf"\b{name}s?\b", text, re.I):
            found.update(d for d in dates if d.weekday() == i)
    return found


_TIME = re.compile(r"\b(\d{1,2})(?::(\d{2}))?\s*(a\.?m\.?|p\.?m\.?)?(?=\W|$)", re.I)


def mentioned_times(text: str) -> set[str]:
    """The clock times a message gives, as HH:MM; one without am/pm under 13 as both ("7:30": 07:30 and 19:30).
    Bare numbers count only with minutes or am/pm ("day 2" isn't a time)."""
    found: set[str] = set()
    for match in _TIME.finditer(text):
        hours, mins, half = int(match.group(1)), match.group(2), (match.group(3) or "").lower()
        if mins is None and not half:
            continue
        minute = int(mins or 0)
        if hours > 23 or minute > 59:
            continue
        if half.startswith("p") and hours < 12:
            found.add(f"{hours + 12:02d}:{minute:02d}")
        elif half.startswith("a"):
            found.add(f"{hours % 12:02d}:{minute:02d}")
        else:
            found.add(f"{hours:02d}:{minute:02d}")
            if 1 <= hours <= 12:
                found.add(f"{(hours % 12) + 12:02d}:{minute:02d}")
    return found


def _bookings(step: Step) -> list[tuple[Optional[int], Optional[date], str]]:
    """The bookings a step made: (day, date, start) as the op gave them (any of the names models use)."""
    if step.tool != "propose_plan_change":
        return []
    found: list[tuple[Optional[int], Optional[date], str]] = []
    for part in _parts(_args(step))[1:]:
        try:
            op = PlanOp.model_validate(part)
        except ValueError:
            continue
        if op.op == "book" and op.start:
            found.append((op.day, op.on_date, op.start))
    return found


def _plain(text: str) -> str:
    return re.sub(r"\s+", " ", text.casefold()).strip()


def _args(step: Step) -> dict[str, object]:
    try:
        raw = json.loads(step.arguments or "{}")
    except json.JSONDecodeError:
        return {}
    return raw if isinstance(raw, dict) else {}


def _parts(args: dict[str, object]) -> list[dict[str, object]]:
    """The step's arguments and each of its ops (propose_plan_change)."""
    ops = args.get("ops") or args.get("operations") or args.get("changes")
    return [args, *(op for op in ops if isinstance(op, dict))] if isinstance(ops, list) else [args]


def _named_stops(step: Step) -> list[str]:
    return [str(part[k]) for part in _parts(_args(step)) for k in _STOP_KEYS if part.get(k)]


def _names(stop: Activity, refs: Iterable[str]) -> bool:
    return any(ref == stop.place_id or (_plain(ref) and _plain(ref) in _plain(stop.name)) for ref in refs)


def _when(d: date) -> str:
    return f"{d.strftime('%a')} {d.strftime('%b')} {d.day}"


def _planned_meal(stop: Activity) -> bool:
    return stop.is_meal and stop.source not in ("pinned", "user")


def _overlap(a: Activity, b: Activity, booked: set[str], on: date) -> str:
    """Two stops that overlap, in words; a booking over a planned meal says how to fix it (the usual case: a
    reservation from a shared file at dinner time)."""
    for booking, meal in ((a, b), (b, a)):
        if visit_key(booking) in booked and _planned_meal(meal):
            return (f"booked {booking.name} at {booking.start_time} overlaps the planned meal {meal.name} "
                    f"({meal.start_time}-{meal.end_time}); remove or move the planned meal")
    return f"{a.name} ({a.start_time}-{a.end_time}) and {b.name} ({b.start_time}-{b.end_time}) overlap on {_when(on)}"


@dataclass(frozen=True)
class Issue:
    steps: frozenset[int]  # the steps (draft.steps indices) it's pinned on
    reason: str  # in words for the traveler (and the model)


@dataclass(frozen=True)
class LeftOut:
    change: str  # the step's change-log line(s)
    reason: str


class ProposalCheck:
    def __init__(self, registry: ToolRegistry, question: str) -> None:
        self.registry = registry
        self.question = question

    def _targets(self, step: Step, ctx: ToolContext, days: Sequence[Day]) -> Optional[set[date]]:
        """The days a step named itself; None when it doesn't say (an add with no day: the first free slot)."""
        by_number = {d.day_index + 1: d.date for d in days}
        targets: set[date] = set()
        if step.tool == "propose_event":
            raw = _args(step)
            event = ctx.events_seen.get(str(raw.get("event_id") or raw.get("id") or raw.get("event") or ""))
            return {event.local_date} if event else None
        args = _args(step)
        for part in _parts(args):
            named = False
            for key in _DAY_KEYS:
                if isinstance(part.get(key), int) and part[key] in by_number:
                    targets.add(by_number[part[key]])  # type: ignore[index]
                    named = True
            for key in _DATE_KEYS:
                try:
                    targets.add(date.fromisoformat(str(part[key])))
                    named = True
                except (KeyError, ValueError):
                    pass
            stops = [str(part[k]) for k in _STOP_KEYS if part.get(k)]
            for d in days:
                if any(_names(a, stops) for a in d.activities):
                    targets.add(d.date)
                    named = True
            if not named and part is not args and part.get("op", part.get("type")) in ("add", "book"):
                return None
        return targets or None

    async def issues(self, ctx: ToolContext) -> list[Issue]:
        draft, snapshot = ctx.change_draft, ctx.snapshot
        if draft.days is None or snapshot is None:
            return []  # a settings change: its own routes check it
        before = list(snapshot.days)
        after = list(draft.days)
        steps = draft.steps
        everyone = frozenset(range(len(steps)))

        def on(day: date) -> frozenset[int]:
            return frozenset(i for i, s in enumerate(steps) if day in s.dates) or everyone

        found: list[Issue] = []
        # 1. Days the traveler didn't mention.
        mentioned = mentioned_dates(self.question, before)
        asked = _plain(self.question)
        for i, step in enumerate(steps):
            named = [ref for ref in _named_stops(step) if _plain(ref) and _plain(ref) in asked]
            stop_days = {d.date for d in before if any(_names(a, named) for a in d.activities)}
            allowed = (mentioned | stop_days) if mentioned else self._targets(step, ctx, before)
            if allowed is None:
                continue
            for extra in sorted(step.dates - allowed):
                found.append(Issue(frozenset({i}), f"it also changes {_when(extra)}, which you didn't ask to change"))
        # 2. Pinned items, must-visits and the traveler's own stops stay put.
        final = {visit_key(a): (d.date, a) for d in after for a in d.activities}
        for day in before:
            for stop in day.activities:
                if not (stop.source in ("pinned", "user") or stop.must_visit):
                    continue
                now = final.get(visit_key(stop))
                if now is not None and (now[0], now[1].start_time, now[1].end_time) == (
                        day.date, stop.start_time, stop.end_time):
                    continue
                touched = on(day.date) | (on(now[0]) if now else frozenset())
                if any(_names(stop, _named_stops(steps[i])) for i in touched if i < len(steps)):
                    continue  # the traveler named it
                kind = "pinned item" if stop.source == "pinned" else "must-visit" if stop.must_visit else "own stop"
                where = (f"moved to {now[1].start_time} on {_when(now[0])}" if now else "dropped")
                found.append(Issue(touched, f"your {kind} {stop.name} would be {where}"))
        new_pins = {item.id: item for item in draft.pin_items}
        for day in after:
            for stop in day.activities:
                item = new_pins.get(stop.pinned_id or "")
                if item and (day.date, stop.start_time, stop.end_time) != (item.date, item.start_time, item.end_time):
                    found.append(Issue(on(day.date), f"{item.title} wouldn't be at its time"))
        # 3. No overlaps (in the days the proposal changes).
        old = {d.date: [(visit_key(a), a.start_time, a.end_time) for a in d.activities] for d in before}
        changed = [d for d in after if old.get(d.date) != [(visit_key(a), a.start_time, a.end_time)
                                                             for a in d.activities]]
        for day in changed:
            stops = sorted(day.activities, key=lambda a: (a.start_time, a.end_time))
            for a, b in zip(stops, stops[1:]):
                if a.end_time > b.start_time:
                    found.append(Issue(on(day.date), _overlap(a, b, draft.booked, day.date)))
        # 4. Every stop has a source.
        pool = {r.place_id for r in await ctx.stored_places()} | set(draft.new_places)
        saved_pins = {item.id for item in ctx.trip.pinned_items}
        events = set(ctx.events_seen)
        there = {visit_key(a) for d in before for a in d.activities}
        for day in changed:
            for stop in day.activities:
                if visit_key(stop) in there or (stop.place_id and stop.place_id in pool):
                    continue
                if stop.source == "pinned" and (stop.pinned_id in saved_pins or (
                        stop.pinned_id in new_pins and (new_pins[stop.pinned_id].source_ref is not None
                                                        and new_pins[stop.pinned_id].source_ref.id in events))):
                    continue
                found.append(Issue(on(day.date), f"{stop.name} isn't one of the trip's places or events"))
        # 5. Bookings at the time asked for.
        asked_times = mentioned_times(self.question)
        by_number = {d.day_index + 1: d.date for d in before}
        booked_at = {(d.date, a.start_time) for d in after for a in d.activities if visit_key(a) in draft.booked}
        for i, step in enumerate(steps):
            for number, on_date, start in _bookings(step):
                when = on_date or by_number.get(number or 0)
                if asked_times and start not in asked_times:
                    found.append(Issue(frozenset({i}), f"the booking is at {start}, not the time you gave"))
                elif when is not None and (when, start) not in booked_at:
                    found.append(Issue(frozenset({i}), f"the booking on {_when(when)} wouldn't be at {start}"))
        return found

    async def drop(self, ctx: ToolContext, issues: Sequence[Issue]) -> list[LeftOut]:
        """Build the proposal again without the steps the issues are pinned on; what was left out, and why. A step
        that no longer works without them is left out too."""
        draft = ctx.change_draft
        bad = {i for issue in issues for i in issue.steps}
        reasons = {i: next(issue.reason for issue in issues if i in issue.steps) for i in bad}
        left: list[LeftOut] = [LeftOut("; ".join(draft.steps[i].lines), reasons[i]) for i in sorted(bad)
                               if i < len(draft.steps)]
        rebuilt = ChangeDraft()
        ctx.change_draft = rebuilt
        for i, step in enumerate(draft.steps):
            if i in bad:
                continue
            result = await self.registry.dispatch(ToolCall(f"rebuild-{i}", step.tool, step.arguments), ctx)
            try:
                ok = json.loads(result.content).get("ok") is True
            except (json.JSONDecodeError, AttributeError):
                ok = False
            if not ok:
                left.append(LeftOut("; ".join(step.lines), "it depended on a change that was left out"))
        return left

    @staticmethod
    def repair_prompt(left: Sequence[LeftOut]) -> str:
        lines = "\n".join(f"- {item.change}: {item.reason}" for item in left)
        return ("Code checked the proposal and took these changes out of it:\n" + lines + "\nIf a fixed version "
                "still does what the traveler asked (every other day, pinned item and must-visit as they are), "
                "propose it with the edit tools; otherwise don't. Then answer. The app tells the traveler what was "
                "left out; don't repeat it.")

    @staticmethod
    def left_out_sentence(left: Sequence[LeftOut]) -> str:
        parts = [f"{item.change} ({item.reason})" for item in left]
        return "I couldn't include " + "; ".join(parts) + "."
