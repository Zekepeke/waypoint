"""The days of a plan being edited, as mutable lists of visits, and placing a visit the way the trip page does: at
a given start, else the first free slot, else pushed in with the stops after it moved later. Used by the edit tools
(tools/write/plan.py) and by the search for conflict-free alternatives (conflicts/alternatives.py).
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import date
from typing import Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.timing import travel_minutes
from recommendation_system.schemas import Activity, Day
from trip_assistant.context.hours import is_open_at, minutes, periods_for
from trip_assistant.tools.read.itinerary import _plain

FIRST_START = 9 * 60  # an added visit is placed no earlier than 09:00 unless a start is given
LAST_END = 23 * 60 + 59
STEP_MIN = 30
MIN_SQUEEZED = 15  # a visit pushed against midnight keeps at least this long, or the edit can't be made


class Problem(Exception):
    """An edit that can't be made as asked; the message goes back to the model."""


def clock(total: int) -> str:
    return f"{total // 60:02d}:{total % 60:02d}"


def _point(activity: Activity) -> Optional[LatLng]:
    return LatLng(activity.location.lat, activity.location.lng) if activity.location else None


def travel_between(a: Activity, b: Activity, config: RecommenderConfig) -> int:
    here, there = _point(a), _point(b)
    return travel_minutes(here, there, config) if here and there else 0


def default_minutes(activity: Activity, config: RecommenderConfig) -> int:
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
            earliest = minutes(before.end_time) + travel_between(before, visit, self.config)
            start = minutes(visit.start_time)
            if start >= earliest:
                break
            end = earliest + minutes(visit.end_time) - start
            if end > LAST_END:
                end = LAST_END
                if end - earliest < MIN_SQUEEZED:
                    raise Problem(f"Day {day_number_of(self, i)} runs out before midnight: pushing the stops after "
                                  f"{anchor.name} later leaves no time for {visit.name}. Drop or move a stop on day "
                                  f"{day_number_of(self, i)}, or put {anchor.name} on another day.")
                squeezed.append(visit.name)
            visits[k] = visit.model_copy(update={"start_time": clock(earliest), "end_time": clock(end)})
        return squeezed

    def fits(self, i: int, visit: Activity, start: int, end: int, *, latest: int, mind_hours: bool) -> bool:
        """`visit` at start..end on day i ends by `latest`, leaves time to get there and on to the next stop, and
        (with `mind_hours`) it's open then (unknown hours count as open, as the planner treats them)."""
        if end > latest:
            return False
        for other in self.visits[i]:
            o_start, o_end = minutes(other.start_time), minutes(other.end_time)
            if o_end <= start:
                if start < o_end + travel_between(other, visit, self.config):
                    return False
            elif o_start >= end:
                if o_start < end + travel_between(visit, other, self.config):
                    return False
            else:
                return False
        if not mind_hours:
            return True
        periods = periods_for(visit.opening_hours)
        return is_open_at(periods, self.days[i].date, clock(start), clock(end)) is not False

    def first_slot(self, i: int, visit: Activity, length: int) -> Optional[int]:
        """The earliest start from 09:00 on day i where `visit` fits without moving anything, trying right after
        each stop and then every half hour: while it's open within the waking day if it can be, else while it's
        open later in the evening, else whenever the day has room (the closure is then a warning on the card)."""
        buffer = self.config.day.buffer_min
        starts = {FIRST_START + k * STEP_MIN for k in range((LAST_END - FIRST_START) // STEP_MIN)}
        for other in self.visits[i]:
            starts.add(minutes(other.end_time) + travel_between(other, visit, self.config) + buffer)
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
        starts = [minutes(o.end_time) + travel_between(o, visit, self.config) + buffer for o in reversed(self.visits[i])]
        starts = [s for s in [*starts, FIRST_START] if s + length <= LAST_END]
        periods = periods_for(visit.opening_hours)
        saved = list(self.visits[i])
        for mind_hours, allow_squeeze in ((True, False), (False, False), (True, True), (False, True)):
            for start in starts:
                if mind_hours and is_open_at(periods, self.days[i].date, clock(start),
                                             clock(start + length)) is False:
                    continue
                trial = visit.model_copy(update={"start_time": clock(start), "end_time": clock(start + length)})
                self.put(i, trial)
                try:
                    squeezed = self.settle(i, trial)
                except Problem:
                    squeezed = None
                self.visits[i] = list(saved)
                if squeezed is not None and (allow_squeeze or not squeezed):
                    return start
        raise Problem(f"Day {day_number_of(self, i)} runs out before midnight even with its other stops pushed later, so "
                      f"{visit.name} ({length} min) doesn't fit. Drop or move a stop on day {day_number_of(self, i)}, make "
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
        placed = visit.model_copy(update={"start_time": clock(begin), "end_time": clock(end)})
        self.put(i, placed)
        for name in self.settle(i, placed):
            self.notes.append(f"{name} on day {day_number_of(self, i)} is cut short to end at 23:59 to fit the stops "
                              "pushed ahead of it.")
        return placed


def day_number_of(plan: Plan, i: int) -> int:
    return plan.days[i].day_index + 1
