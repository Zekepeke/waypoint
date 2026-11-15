"""The change set an assistant turn is building: every edit tool call in the turn adds to one draft, so the traveler
gets one preview card for the turn however many calls it took. A draft lives only for its turn, in memory; the turn
saves it as a pending ChangeSet (models.py) when it ends. Nothing here writes to the trip.
"""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Optional

from recommendation_system.schemas import Activity, Day, Recommendation
from recommendation_system.schemas.plan_edit import DayEditIn, PlanEditRequest, PlannedVisitIn
from trip_assistant.changes.models import (
    ChangePreview,
    ConflictView,
    DayDiff,
    FieldDiff,
    TripFieldChanges,
    VisitChange,
    visit_key,
    visit_view,
)

@dataclass(frozen=True)
class Alternative:
    """A version of the turn's plan edit without its conflicts (conflicts/alternatives.py): the whole plan as it
    would leave it, and a line saying how it differs."""

    label: str
    days: tuple[Day, ...]


# Applying a settings change plans the trip again, which replaces the itinerary's edits; the two can't be one change.
MIXED = ("A change to the trip's settings plans the itinerary again, so it can't be combined with itinerary edits in "
         "one proposal. Propose one now and the other after it's applied.")


@dataclass
class ChangeDraft:
    days: Optional[tuple[Day, ...]] = None  # the plan with every edit so far (None: no plan edit yet)
    summary: list[str] = field(default_factory=list)  # the change log so far
    trip_changes: Optional[TripFieldChanges] = None  # new trip settings so far
    fields: list[FieldDiff] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)  # what the plan edits so far run into (changes/verify.py)
    notes: list[str] = field(default_factory=list)  # warnings from the edits themselves, part of `warnings`
    # Booked places the trip's data doesn't have (changes/booking.py), by place_id: they join the trip's places
    # when the change is applied.
    new_places: dict[str, Recommendation] = field(default_factory=dict)
    booked: set[str] = field(default_factory=set)  # visits booked at a fixed time (visit_key): alternatives keep them
    conflicts: list[ConflictView] = field(default_factory=list)  # the plan edit's warnings, structured
    alternatives: list[Alternative] = field(default_factory=list)  # versions of it without the blocking ones

    @property
    def is_empty(self) -> bool:
        return self.days is None and self.trip_changes is None and not self.summary

    def propose_trip(self, changes: TripFieldChanges, fields: Sequence[FieldDiff], lines: Sequence[str]) -> None:
        """Replace the settings proposed so far (`changes` already includes them) and their before/after."""
        self.trip_changes = changes
        kept = {f.field for f in fields}
        self.fields = [f for f in self.fields if f.field not in kept] + list(fields)
        self.summary.extend(lines)

    def current_days(self, planned: Sequence[Day]) -> tuple[Day, ...]:
        """The plan as the draft would leave it: `planned` (the stored plan) with the edits so far."""
        return self.days if self.days is not None else tuple(planned)

    def propose_days(self, days: Sequence[Day], lines: Sequence[str], warnings: Sequence[str] = (),
                     notes: Sequence[str] = (), conflicts: Sequence[ConflictView] = (),
                     alternatives: Sequence[Alternative] = ()) -> None:
        """`warnings`, `conflicts` and `alternatives` are for the whole plan as edited so far, so they replace the
        last call's; `notes` are what one edit ran into (a visit cut short, an excluded place put back), kept for the
        rest of the turn."""
        self.days = tuple(days)
        self.summary.extend(lines)
        self.notes.extend(n for n in notes if n not in self.notes)
        self.warnings = [*warnings, *self.notes]
        self.conflicts = list(conflicts)
        self.alternatives = list(alternatives)

    def plan_edit(self) -> Optional[PlanEditRequest]:
        return plan_edit_from(self.days) if self.days is not None else None

    def booked_places(self) -> list[Recommendation]:
        """The new places the proposed days still have (an edit later in the turn may have taken one out again)."""
        planned = {a.place_id for d in self.days or () for a in d.activities if a.place_id}
        return [rec for place_id, rec in self.new_places.items() if place_id in planned]


def plan_edit_from(days: Sequence[Day]) -> PlanEditRequest:
    """The days as PUT /plan/days takes them: every day, each visit's place, order and times."""
    return PlanEditRequest(days=[
        DayEditIn(date=day.date, activities=[
            PlannedVisitIn(place_id=a.place_id, pinned_id=a.pinned_id, name=a.name, is_meal=a.is_meal,
                           start_time=a.start_time, end_time=a.end_time)
            for a in day.activities
        ])
        for day in days
    ])


def _slot(activity: Activity) -> tuple[str, str]:
    return activity.start_time, activity.end_time


def build_preview(before: Sequence[Day], after: Sequence[Day]) -> ChangePreview:
    """Each day the edit changes, before and after, with every visit marked added, removed, moved or retimed."""
    old_days = {d.date: d for d in before}
    day_of = {visit_key(a): d.date for d in before for a in d.activities}
    still_planned = {visit_key(a) for d in after for a in d.activities}
    diffs: list[DayDiff] = []
    for day in after:
        old = old_days.get(day.date)
        old_acts = old.activities if old else []
        old_slots = {visit_key(a): _slot(a) for a in old_acts}
        if [(visit_key(a), _slot(a)) for a in old_acts] == [(visit_key(a), _slot(a)) for a in day.activities]:
            continue
        new_keys = {visit_key(a) for a in day.activities}

        def change_of(activity: Activity) -> Optional[VisitChange]:
            key = visit_key(activity)
            if key in old_slots:
                return "retimed" if old_slots[key] != _slot(activity) else None
            return "moved" if key in day_of else "added"

        diffs.append(DayDiff(
            date=day.date, day_number=day.day_index + 1, stop_name=day.stop_name,
            before=[visit_view(a, None if visit_key(a) in new_keys else
                               "moved" if visit_key(a) in still_planned else "removed") for a in old_acts],
            after=[visit_view(a, change_of(a)) for a in day.activities],
        ))
    return ChangePreview(days=diffs)
