"""Applying and undoing an assistant change that carries days saved as previewed (Story 12): days planned again
(replan_day) or with an event pinned in (propose_event), and the events it pins.

Apply, in the change store's one transaction (repository.transact: the version check and bump, every write or none):
- each previewed day is checked against its hash (Story 11's day_hash) and written exactly as it is;
- the change's other days go through apply_plan_edits as any assistant edit does (the pins it adds held like saved
  ones);
- the places' statuses follow the plan as it ends up: on it, "scheduled" on their day; taken off it (made way for an
  event, or not picked when a day was planned again), back to the suggestions;
- the events are added to trip.pinnedItems. Nothing else on the trip is written (lodging, dates, members...).

Undo puts back the days and statuses (service.undo_decision, as for any plan edit) and takes the events back out of
trip.pinnedItems, leaving any pinned since alone.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Sequence
from datetime import datetime, timezone
from typing import Any

from app.errors import ChangeStale, PlanEditInvalid
from app.services.pinned_items import block_of
from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.scheduling.one_day import day_hash
from recommendation_system.scheduling.pinned import pinned_activity
from recommendation_system.schemas import Day, Recommendation
from recommendation_system.schemas.plan_edit import PlanEditRequest, PlannedVisitIn
from trip_assistant.changes.draft import ChangeDraft, build_preview
from trip_assistant.changes.models import ChangeSet, EventLine, ProposalLine, RecStatus
from trip_assistant.changes.repository import Outcome, PlanState

CHANGED = "This change's proposed days were changed after it was made, so it wasn't applied. Ask the assistant again."


def carries_days(change: ChangeSet) -> bool:
    """An assistant change with days saved as previewed or events to pin (a regenerated day is its own kind)."""
    return change.kind is None and bool(change.replace_days or change.pin_items)


def _statuses(recs: Sequence[Recommendation], days: Sequence[Day]) -> list[Recommendation]:
    """The places whose status the plan as it ends up changes (apply_plan_edits' rule, over the whole plan)."""
    placed = {a.place_id: d.date for d in days for a in d.activities if a.place_id}
    changed: list[Recommendation] = []
    for rec in recs:
        on = placed.get(rec.place_id)
        if on is not None and (rec.status != "scheduled" or rec.scheduled_date != on):
            changed.append(rec.model_copy(update={"status": "scheduled", "scheduled_date": on}))
        elif on is None and rec.status == "scheduled":
            changed.append(rec.model_copy(update={"status": "suggested", "scheduled_date": None}))
    return changed


def apply_outcome(change: ChangeSet, state: PlanState, recs: list[Recommendation], caller_uid: str,
                  config: RecommenderConfig, after_version: Callable[[list[Day]], str]) -> Outcome:
    """`recs`: the places the change touches, with the ones it books (service.with_booked). The caller has checked
    the change is pending and made against the plan as it is. `after_version(days)`: the plan's version once written."""
    if change.plan_edit is None:
        raise ChangeStale("This change has nothing to apply to the itinerary. Ask the assistant again.")
    replaced = {d.date: d for d in change.replace_days or []}
    if len(change.replace_hashes) != len(change.replace_days or []) or any(
            day_hash(day) != expected for day, expected in zip(change.replace_days or [], change.replace_hashes)):
        raise ChangeStale(CHANGED)
    trip = state.trip
    now = {d.date: d for d in state.days}
    if set(replaced) - set(now):
        raise ChangeStale()
    # The previewed days go in as they are; for apply_plan_edits they keep only their saved pinned stops (which it
    # requires), so it checks and places the change's other days.
    edit = PlanEditRequest(days=[
        day_edit if day_edit.date not in replaced else day_edit.model_copy(update={"activities": [
            PlannedVisitIn(pinned_id=a.pinned_id, name=a.name, is_meal=a.is_meal, start_time=a.start_time,
                           end_time=a.end_time)
            for a in now[day_edit.date].activities if a.source == "pinned" and a.pinned_id]})
        for day_edit in change.plan_edit.days])
    new_pins = {item.id: (item.date, pinned_activity(block_of(item, trip.start_date, trip.end_date)))
                for item in change.pin_items if item.date not in replaced}
    try:
        edited, _ = apply_plan_edits(state.days, recs, edit, config, check_hours=False, extra_pinned=new_pins)
    except PlanEditInvalid as exc:  # the plan is the same, so only the places' data can have changed
        raise ChangeStale(exc.message) from exc
    after_days = [replaced.get(d.date, d) for d in edited]
    changed_dates = {d.date for d in build_preview(state.days, after_days).days}
    by_date = {d.date: d for d in after_days}
    moved = _statuses(recs, after_days)
    before = {r.place_id: r for r in recs}
    trip_updates: dict[str, Any] = {}
    if change.pin_items:
        trip_updates["pinnedItems"] = [*(state.trip_doc.get("pinnedItems") or []),
                                       *(item.model_dump(by_alias=True, mode="json") for item in change.pin_items)]
    return Outcome(
        change=change.model_copy(update={
            "status": "applied", "applied_at": datetime.now(timezone.utc), "applied_by": caller_uid,
            "after_version": after_version(after_days),
            "before_recs": [RecStatus(place_id=r.place_id, status=before[r.place_id].status,
                                      scheduled_date=before[r.place_id].scheduled_date) for r in moved],
        }),
        write_days=[by_date[d] for d in sorted(changed_dates)],
        write_recs=moved,
        save_before=[now[d] for d in sorted(changed_dates)],
        trip_updates=trip_updates,
    )


def undo_trip_updates(change: ChangeSet, state: PlanState) -> dict[str, Any]:
    """What Undo writes to the trip besides the plan: trip.pinnedItems without the events this change pinned."""
    if not change.pin_items:
        return {}
    ours = {item.id for item in change.pin_items}
    return {"pinnedItems": [i for i in state.trip_doc.get("pinnedItems") or [] if i.get("id") not in ours]}



def proposal_lines(draft: ChangeDraft) -> list[ProposalLine]:
    """The draft's changes, one line each, for the card (Story 12): a day planned again with its settings and the
    planner's reasons, an event pinned with its time and venue, and every other edit or setting as its change-log
    line. Empty for a draft with no recorded steps (the card then shows the change log)."""
    days = {d.date: d for d in draft.days or ()}
    lines: list[ProposalLine] = []
    for step in draft.steps:
        try:
            args = json.loads(step.arguments or "{}")
        except json.JSONDecodeError:
            args = {}
        args = args if isinstance(args, dict) else {}
        text = "; ".join(step.lines)
        if step.tool == "replan_day":
            day = next((days[d] for d in sorted(step.dates) if d in days), None)
            lines.append(ProposalLine(
                kind="replan", text=text, on_date=day.date if day else None,
                day_number=day.day_index + 1 if day else None, pace=str(args.get("pace") or "default"),
                indoor_only=bool(args.get("indoor_only")), reasons=list(day.reasons) if day else []))
        elif step.tool == "propose_event":
            event_id = str(args.get("event_id") or args.get("id") or args.get("event") or "")
            item = next((p for p in draft.pin_items if p.source_ref and p.source_ref.id == event_id), None)
            day = days.get(item.date) if item else None
            lines.append(ProposalLine(
                kind="event", text=text, on_date=item.date if item else None,
                day_number=day.day_index + 1 if day else None,
                event=EventLine(title=item.title, start=item.start_time, end=item.end_time, venue=item.venue.name,
                                sample=item.id in draft.sample_pins) if item else None))
        else:
            kind = "settings" if step.tool == "propose_trip_change" else "edit"
            lines.extend(ProposalLine(kind=kind, text=line) for line in step.lines)
    return lines
