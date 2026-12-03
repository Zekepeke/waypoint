"""Versions of a conflicted plan edit without its conflicts (Story 10), worked out in code: for each conflict, the fixes
a travel planner would try, each checked again by check_change_set, so only versions with no blocking conflict are
offered (at most MAX_ALTERNATIVES, next to the original on its card, each with its own Apply).

  closed          the same visit at another time that day when it's open, or on another day
  overlap/travel  the visit started late enough to get there (later stops pushed back), or another free slot that day,
                  or another day
  rain            another day without rain forecast, or a nearby place indoors (open then) in its slot
  budget          a nearby, cheaper place of the same kind in the costliest changed visit's slot, or the change
                  without the costliest place it adds (when it adds more than one)

A visit the traveler booked at a fixed time is never moved: for an overlap with a booking, the other visit moves (or,
a planned meal overlapping a booked one, is dropped). A version that leaves the plan as it was isn't offered.
When fixing one conflict leaves another, the fix for that one is tried on top (two deep), so a change with two
problems can still get an alternative that solves both.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from datetime import date
from itertools import zip_longest
from typing import Any, Optional

from app.errors import PlanEditInvalid
from recommendation_system.budget.lodging import LiveCosts
from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.scheduling.edits import activity_from_recommendation, apply_plan_edits
from recommendation_system.schemas import Activity, Day, DayWeather, Recommendation
from trip_assistant.changes.draft import Alternative, build_preview, plan_edit_from
from trip_assistant.changes.models import visit_key
from trip_assistant.changes.schedule import Plan, Problem, clock, travel_between
from trip_assistant.conflicts.check import BLOCKING, Conflict, check_change_set
from trip_assistant.context.hours import is_open_at, minutes, periods_for
from trip_assistant.context.weather import OUTDOOR

MAX_ALTERNATIVES = 2
MAX_DEPTH = 2  # fixes stacked to clear a change's conflicts
SWAP_RADIUS_KM = 3.0
SWAPS_TRIED = 3

# A fix: how it reads on the card, and the plan it leaves (before apply_plan_edits works out travel again).
Fix = tuple[str, Plan]


def _alternate(first: Iterator[Fix], second: Iterator[Fix]) -> Iterator[Fix]:
    """One of each kind of fix in turn, so the alternatives offered aren't all the same kind."""
    for pair in zip_longest(first, second):
        yield from (fix for fix in pair if fix is not None)


def _blocking(conflicts: Sequence[Conflict]) -> list[Conflict]:
    return [c for c in conflicts if c.kind in BLOCKING]


def _locate(plan: Plan, conflict: Conflict) -> Optional[tuple[int, Activity]]:
    for i, day in enumerate(plan.days):
        if day.day_index + 1 == conflict.day:
            for activity in plan.visits[i]:
                if visit_key(activity) == conflict.visit:
                    return i, activity
    return None


def _length(activity: Activity) -> int:
    return minutes(activity.end_time) - minutes(activity.start_time)


def _open(rec_or_visit: Recommendation | Activity, on: date, start: str, end: str) -> bool:
    return is_open_at(periods_for(rec_or_visit.opening_hours), on, start, end) is not False


def _point(item: Recommendation | Activity) -> Optional[LatLng]:
    return LatLng(item.location.lat, item.location.lng) if item.location else None


class _Search:
    def __init__(self, before: Sequence[Day], stored: Sequence[Recommendation], places: Sequence[Recommendation],
                 booked: set[str], config: RecommenderConfig, latest: Optional[dict[str, Any]],
                 forecasts: Mapping[date, DayWeather], live: Optional[LiveCosts] = None) -> None:
        self.before, self.stored, self.places, self.booked = list(before), list(stored), places, booked
        self.config, self.latest, self.forecasts, self.live = config, latest, forecasts, live
        self.meal_categories = set(config.meals.categories)

    def settle(self, plan: Plan) -> Optional[list[Day]]:
        """The plan as saving it would leave it (travel between stops worked out again), or None if it can't be."""
        days = [day.model_copy(update={"activities": visits}) for day, visits in zip(plan.days, plan.visits)]
        try:
            edited, _ = apply_plan_edits(self.before, self.stored, plan_edit_from(days), self.config,
                                         check_hours=False)
        except PlanEditInvalid:
            return None
        return edited

    def conflicts(self, days: Sequence[Day]) -> list[Conflict]:
        return check_change_set(self.before, days, latest=self.latest, forecasts=self.forecasts, live=self.live)

    # ---- fixes ----

    def _moved(self, days: Sequence[Day], i: int, visit: Activity, target: int, why: str,
               open_then: bool = False) -> Optional[Fix]:
        """`visit` in the first free slot of day `target` (where it fits and is open, if it can be). `open_then`:
        only a slot it's open in (a fix for its being closed that says "when it's open" must be one)."""
        plan = Plan(days, self.config)
        plan.remove(i, visit)
        start = plan.first_slot(target, visit, _length(visit))
        if start is None or (target == i and clock(start) == visit.start_time):
            return None
        if open_then and not _open(visit, plan.days[target].date, clock(start), clock(start + _length(visit))):
            return None
        plan.put(target, visit.model_copy(update={"start_time": clock(start),
                                                  "end_time": clock(start + _length(visit))}))
        where = "that day" if target == i else f"on day {plan.days[target].day_index + 1}"
        return f"{visit.name} at {clock(start)} {where} instead{why}", plan

    def _pushed(self, days: Sequence[Day], i: int, visit: Activity) -> Optional[Fix]:
        """`visit` started once there's time to get there from the stop before it, the stops after it pushed later."""
        plan = Plan(days, self.config)
        visits = plan.visits[i]
        at = next(k for k, a in enumerate(visits) if a is visit)
        if at == 0:
            return None
        before = visits[at - 1]
        start = minutes(before.end_time) + travel_between(before, visit, self.config)
        plan.remove(i, visit)
        try:
            placed = plan.place(i, visit, clock(start), _length(visit))
        except Problem:
            return None
        return f"{visit.name} at {placed.start_time} instead, leaving time to get there from {before.name}", plan

    def _swapped(self, days: Sequence[Day], i: int, visit: Activity, keep: Callable[[Recommendation], bool],
                 why: Callable[[Recommendation, float], str]) -> Iterator[Fix]:
        """`visit` replaced, in its slot, by each of the nearest trip places `keep` accepts that are open then."""
        here = _point(visit)
        if here is None:
            return
        planned = {a.place_id for day in days for a in day.activities if a.place_id}
        on = days[i].date
        options: list[tuple[float, Recommendation]] = []
        for rec in self.places:
            there = _point(rec)
            if (rec.place_id in planned or rec.category == "lodging" or there is None
                    or (rec.category in self.meal_categories) != visit.is_meal or not keep(rec)
                    or not _open(rec, on, visit.start_time, visit.end_time)):
                continue
            km = haversine_km(here, there)
            if km <= SWAP_RADIUS_KM:
                options.append((km, rec))
        options.sort(key=lambda o: (round(o[0] * 2) / 2, -o[1].score))  # nearest half-km first, then best fit
        for km, rec in options[:SWAPS_TRIED]:
            plan = Plan(days, self.config)
            plan.remove(i, visit)
            plan.put(i, activity_from_recommendation(rec, self.config).model_copy(
                update={"start_time": visit.start_time, "end_time": visit.end_time}))
            yield f"{rec.name} instead of {visit.name}{why(rec, km)}", plan

    def fixes(self, days: Sequence[Day], conflict: Conflict) -> Iterator[Fix]:
        plan = Plan(days, self.config)
        if conflict.kind == "budget":
            yield from self._cheaper(days)
            return
        found = _locate(plan, conflict)
        if found is None:
            return
        i, visit = found
        if conflict.kind in ("overlap", "travel") and conflict.visit in self.booked:
            at = plan.visits[i].index(visit)
            if at == 0 or visit_key(plan.visits[i][at - 1]) in self.booked:
                return
            other = plan.visits[i][at - 1]  # the booking stays put; the stop before it gives way
            if other.is_meal and visit.is_meal:  # a booked dinner replaces the planned one
                dropped = Plan(days, self.config)
                dropped.remove(i, other)
                yield f"Without {other.name}, since {visit.name} is a meal at that time", dropped
                return
            yield from self._other_slots(days, i, other, ", clear of the booking")
            return
        if visit_key(visit) in self.booked:
            return
        if conflict.kind == "closed":
            yield from self._other_slots(days, i, visit, ", when it's open", open_then=True)
        elif conflict.kind in ("overlap", "travel"):
            pushed = self._pushed(days, i, visit)
            if pushed is not None:
                yield pushed
            yield from self._other_slots(days, i, visit, ", with time to get there")
        elif conflict.kind == "rain":  # a dry day first, then a place indoors, then the other days
            other_days = (moved for j in self._other_days(days, i)
                          if (moved := self._moved(days, i, visit, j, ", on a day without rain forecast")))
            yield from _alternate(other_days, self._swapped(days, i, visit, lambda r: r.category not in OUTDOOR,
                                                           lambda r, km: f" (indoors, {km:.1f} km away)"))

    def _other_days(self, days: Sequence[Day], i: int) -> list[int]:
        return sorted((j for j in range(len(days)) if j != i), key=lambda j: abs(j - i))

    def _other_slots(self, days: Sequence[Day], i: int, visit: Activity, why: str,
                     open_then: bool = False) -> Iterator[Fix]:
        for j in [i, *self._other_days(days, i)]:
            moved = self._moved(days, i, visit, j, why, open_then)
            if moved is not None:
                yield moved

    def _cheaper(self, days: Sequence[Day]) -> Iterator[Fix]:
        """The costliest visit this change added or moved swapped for a cheaper place of the same kind nearby, and
        the change without one of the places it adds (the costliest first), in turn."""
        slots = {visit_key(a): (d.date, a.start_time) for d in self.before for a in d.activities}
        changed = [(i, a) for i, d in enumerate(days) for a in d.activities
                   if slots.get(visit_key(a)) != (d.date, a.start_time) and visit_key(a) not in self.booked
                   and a.estimated_cost_usd]
        if not changed:
            return
        i, visit = max(changed, key=lambda c: c[1].estimated_cost_usd or 0.0)
        cost = visit.estimated_cost_usd or 0.0
        swaps = self._swapped(
            days, i, visit,
            # The same kind of place: a dinner at a restaurant gets a cheaper restaurant, not a breakfast cafe that
            # happens to be open then (seen live 2026-11-06: "La Desayunería instead of Disfrutar").
            lambda r: r.estimated_cost_usd is not None and r.estimated_cost_usd < cost - 1
            and r.category == visit.category,
            lambda r, km: f" (about ${r.estimated_cost_usd:,.0f} instead of ${cost:,.0f}, {km:.1f} km away)")
        yield from _alternate(swaps, self._without_added(days, [(j, a) for j, a in changed if visit_key(a) not in slots]))

    def _without_added(self, days: Sequence[Day], added: Sequence[tuple[int, Activity]]) -> Iterator[Fix]:
        """The change without one of the places it adds to the plan, the costliest first, the rest kept. (A change
        that adds only that one would be the plan as it was, which isn't offered.)"""
        # A meal isn't dropped to save money (a swapped-in dinner taken out leaves the day with none): a cheaper
        # place to eat is the fix, offered above.
        for i, visit in sorted(((i, a) for i, a in added if not a.is_meal), key=lambda c: -(c[1].estimated_cost_usd or 0.0)):
            plan = Plan(days, self.config)
            plan.remove(i, visit)
            yield f"Without {visit.name} (about ${visit.estimated_cost_usd or 0:,.0f}), keeping the rest", plan

    # ---- the search ----

    def search(self, days: Sequence[Day], conflicts: Sequence[Conflict], labels: tuple[str, ...],
               found: list[Alternative], seen: set[tuple[tuple[str, str, str], ...]],
               shapes: set[tuple[tuple[str, str], ...]]) -> None:
        blocking = _blocking(conflicts)
        for label, plan in self.fixes(days, blocking[0]):
            if len(found) >= MAX_ALTERNATIVES:
                return
            settled = self.settle(plan)
            if settled is None or not build_preview(self.before, settled).days:  # that's not changing anything
                continue
            signature = tuple((d.date.isoformat(), visit_key(a), a.start_time) for d in settled for a in d.activities)
            # The same visits on the same days as an alternative already offered, a few minutes apart: not a
            # different option.
            shape = tuple((d.date.isoformat(), visit_key(a)) for d in settled for a in d.activities)
            if signature in seen or shape in shapes:
                continue
            seen.add(signature)
            left = _blocking(self.conflicts(settled))
            if not left:
                shapes.add(shape)
                # A step about a place a later step took out ("X at 17:45 instead; Without X") says nothing, and
                # neither does one a later step moved again ("X at 20:30 that day; X at 16:30 on day 14"): the
                # label says where things end up.
                names = {a.name for d in (*days, *settled) for a in d.activities}
                gone = {a.name for d in days for a in d.activities} - {a.name for d in settled for a in d.activities}
                chain = [*labels, label]
                steps = [step for k, step in enumerate(labels)
                         if not any(step.startswith(f"{name} ") and (name in gone or any(
                             later.startswith(f"{name} ") for later in chain[k + 1:])) for name in names)]
                found.append(Alternative(label="; ".join([*steps, label]), days=tuple(settled)))
            elif len(labels) + 1 < MAX_DEPTH and len(left) < len(blocking):
                self.search(settled, left, (*labels, label), found, seen, shapes)


def find_alternatives(
    *,
    before: Sequence[Day],
    proposed: Sequence[Day],
    conflicts: Sequence[Conflict],
    stored: Sequence[Recommendation],
    places: Sequence[Recommendation],
    booked: set[str],
    config: RecommenderConfig,
    latest: Optional[dict[str, Any]] = None,
    forecasts: Optional[Mapping[date, DayWeather]] = None,
    live: Optional[LiveCosts] = None,
) -> list[Alternative]:
    """Up to MAX_ALTERNATIVES versions of `proposed` (an edit of `before`, with `conflicts`) without a blocking
    conflict. `stored`: every place the plan may hold (with any the change books); `places`: those that may be
    swapped in; `booked`: visits at a fixed time, never moved."""
    if not _blocking(conflicts):
        return []
    search = _Search(before, stored, places, booked, config, latest, forecasts or {}, live)
    found: list[Alternative] = []
    search.search(proposed, conflicts, (), found, set(), set())
    return found
