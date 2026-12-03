"""Turning a turn's draft into a pending change set, and the traveler's decisions on it: apply, discard or undo.

Applying a plan edit does what saving a hand edit does (apply_plan_edits on the stored plan, the same function
PUT /plan/days runs, except that a place closed at its new time doesn't stop it: the traveler asked for it, and the
card warned them) inside one transaction that first checks the plan is still the one the change was made against.
It keeps the days it replaces and the recommendation statuses it moves, so Undo can put them back exactly. Undo
refuses once the trip has changed again since (a later edit would be silently thrown away).

A change to the trip's settings can't be one transaction: each setting is written by the route that already changes
it, then the trip is planned again (a few seconds). So Apply first checks the plan and keeps what it will replace
(the fields, every day, the generation record) while marking the change "applying"; then writes and plans; then
marks it applied. If writing or planning fails, everything kept is put back and the change is pending again. Undo
puts the same things back, without planning again (fast, and no place lookups).
"""

from __future__ import annotations

import uuid
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import replace
from datetime import datetime, timezone
from typing import Any, Optional

from fastapi.concurrency import run_in_threadpool

from app.errors import ChangeAlreadyDecided, ChangeStale, PlanEditInvalid
from app.services import must_visit_rules
from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas import Day, Recommendation
from trip_assistant.changes.draft import ChangeDraft, build_preview, plan_edit_from
from trip_assistant.changes.models import ChangePreview, ChangeSet, RecStatus, TripFieldChanges
from trip_assistant.changes.proposal import apply_outcome, carries_days, proposal_lines, undo_trip_updates
from trip_assistant.changes.repository import DELETE, ChangeStore, Decide, Outcome, PlanState
from trip_assistant.context.snapshot import TripSnapshot, build_snapshot


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_change_set(draft: ChangeDraft, snapshot: TripSnapshot, conversation_id: str, created_by: str) -> ChangeSet:
    """The turn's draft as a pending change set, made against the plan the turn read. Its alternatives
    (alternative_change_sets) get their ids here."""
    plan_edit = draft.plan_edit()
    preview = build_preview(snapshot.days, draft.days) if draft.days is not None else ChangePreview()
    preview = preview.model_copy(update={"fields": list(draft.fields)})
    # Story 12: the days saved as previewed (those still different from the plan) and the events to pin.
    stored = {d.date: d for d in snapshot.days}
    kept = [r for r in draft.replaced.values() if draft.days is not None and r.day in draft.days
            and r.day != stored.get(r.day.date)]
    return ChangeSet(
        id=uuid.uuid4().hex,
        trip_id=snapshot.trip_id,
        conversation_id=conversation_id,
        created_by=created_by,
        created_at=_now(),
        base_version=snapshot.plan_version,
        summary=list(draft.summary),
        warnings=list(draft.warnings),
        conflicts=list(draft.conflicts),
        alternative_ids=[uuid.uuid4().hex for _ in draft.alternatives],
        plan_edit=plan_edit,
        new_places=draft.booked_places(),
        trip_changes=draft.trip_changes,
        preview=preview,
        replace_days=[r.day for r in kept] or None,
        replace_hashes=[r.hash for r in kept],
        pin_items=list(draft.pin_items),
        lines=proposal_lines(draft),
        left_out=list(draft.left_out),
    )


def alternative_change_sets(draft: ChangeDraft, change: ChangeSet, snapshot: TripSnapshot) -> list[ChangeSet]:
    """The draft's alternatives (conflicts/alternatives.py) as pending change sets of their own, offered with
    `change` (new_change_set gave them their ids): each is the whole edit with its fix, against the same plan."""
    sets: list[ChangeSet] = []
    for change_id, alternative in zip(change.alternative_ids, draft.alternatives):
        planned = {a.place_id for d in alternative.days for a in d.activities if a.place_id}
        sets.append(change.model_copy(update={
            "id": change_id,
            "summary": [alternative.label],
            "warnings": [],
            "conflicts": [],
            "alternative_ids": [],
            "alternative_of": change.id,
            "label": alternative.label,
            "plan_edit": plan_edit_from(alternative.days),
            "new_places": [r for r in change.new_places if r.place_id in planned]
            + [r for pid, r in draft.new_places.items() if pid in planned
               and pid not in {n.place_id for n in change.new_places}],
            "preview": build_preview(snapshot.days, alternative.days),
            # Story 12: only the previewed days the alternative leaves as they are; it changed the others.
            **_kept_previewed(change, alternative.days),
        }))
    return sets


def _kept_previewed(change: ChangeSet, days: Sequence[Day]) -> dict[str, Any]:
    pairs = [(d, h) for d, h in zip(change.replace_days or [], change.replace_hashes) if d in days]
    return {"replace_days": [d for d, _ in pairs] or None, "replace_hashes": [h for _, h in pairs]}


def plan_version(state: PlanState, days: Optional[Sequence[Day]] = None, *, after_bump: bool = False) -> str:
    """The plan's version token. `after_bump` is the token once this transaction's own edit has bumped the trip's
    version (Story 12: every edit does, in the transaction that makes it), which Undo later has to match."""
    trip = state.trip.model_copy(update={"version": state.trip.version + 1}) if after_bump else state.trip
    return build_snapshot(trip, list(days if days is not None else state.days), state.latest).plan_version


def touched_places(change: ChangeSet, days: Sequence[Day], before: Sequence[Day]) -> set[str]:
    """Every place the plan has now, the change would place, or the change replaced: their statuses may move."""
    ids = {a.place_id for group in (days, before) for d in group for a in d.activities if a.place_id}
    if change.plan_edit is not None:
        ids |= {v.place_id for d in change.plan_edit.days for v in d.activities if v.place_id}
    return ids


def with_booked(recs: Sequence[Recommendation], change: ChangeSet) -> list[Recommendation]:
    """The trip's places with the ones the change books that it doesn't have yet (changes/booking.py)."""
    known = {r.place_id for r in recs}
    return [*recs, *(r for r in change.new_places if r.place_id not in known)]


def _require(change: ChangeSet, status: str) -> None:
    if change.status != status:
        raise ChangeAlreadyDecided()


def apply_decision(caller_uid: str, config: RecommenderConfig) -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "pending")
        assert state is not None
        if plan_version(state) != change.base_version:
            raise ChangeStale()
        if carries_days(change):  # Story 12: days saved as previewed, events pinned (changes/proposal.py)
            return apply_outcome(change, state, with_booked(state.recs, change), caller_uid, config,
                                 lambda days: plan_version(state, days, after_bump=True))
        if change.plan_edit is None:
            raise ChangeStale("This change has nothing to apply to the itinerary. Ask the assistant again.")
        recs = with_booked(state.recs, change)
        try:
            edited, moved = apply_plan_edits(state.days, recs, change.plan_edit, config, check_hours=False)
        except PlanEditInvalid as exc:  # the plan is the same, so only the places' data can have changed
            raise ChangeStale(exc.message) from exc
        changed_dates = {d.date for d in build_preview(state.days, edited).days}
        old = {d.date: d for d in state.days}
        by_date = {d.date: d for d in edited}
        after_days = [by_date[d.date] if d.date in changed_dates else d for d in state.days]
        recs_before = {r.place_id: r for r in recs}
        return Outcome(
            change=change.model_copy(update={
                "status": "applied",
                "applied_at": _now(),
                "applied_by": caller_uid,
                "after_version": plan_version(state, after_days, after_bump=True),
                "before_recs": [RecStatus(place_id=r.place_id, status=recs_before[r.place_id].status,
                                          scheduled_date=recs_before[r.place_id].scheduled_date) for r in moved],
            }),
            write_days=[by_date[d] for d in sorted(changed_dates)],
            write_recs=list(moved),
            save_before=[old[d] for d in sorted(changed_dates)],
        )

    return decide


def discard_decision() -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "pending")
        return Outcome(change=change.model_copy(update={"status": "discarded", "discarded_at": _now()}))

    return decide


def _field(doc: dict[str, Any], path: str) -> tuple[bool, Any]:
    node: Any = doc
    for key in path.split("."):
        if not isinstance(node, dict) or key not in node:
            return False, None
        node = node[key]
    return True, node


def _put_back(change: ChangeSet, state: PlanState, *, same_time: bool) -> Outcome:
    """What restores a settings change: the trip's fields, every day as it was (and no others), the generation
    record, and the trip's places: the whole pool as it was (planning again replaced it, adding a new destination's
    places to Additional Activities), or for a change applied before the pool was kept, the statuses of the places
    those days do or don't plan. `same_time` also puts back the trip's updatedAt, as if it never changed (a failed
    Apply, which can then be tried again); Undo is a change of its own."""
    kept_dates = {d.date for d in state.before}
    planned = {a.place_id: d.date for d in state.before for a in d.activities if a.place_id}
    recs = []
    for rec in state.recs if not state.has_before_pool else ():
        on = planned.get(rec.place_id)
        if on is not None and (rec.status != "scheduled" or rec.scheduled_date != on):
            recs.append(rec.model_copy(update={"status": "scheduled", "scheduled_date": on}))
        elif on is None and rec.status == "scheduled":
            recs.append(rec.model_copy(update={"status": "suggested", "scheduled_date": None}))
    saved = state.before_trip or {}
    fields = dict(saved.get("fields") or {})
    if not same_time:
        fields.pop("updatedAt", None)
    return Outcome(
        change=change,
        write_days=list(state.before),
        delete_days=[d.date for d in state.days if d.date not in kept_dates],
        write_recs=recs,
        trip_updates={**fields, **{path: DELETE for path in saved.get("absent") or []}},
        write_latest=state.before_latest,
        restore_pool=state.has_before_pool,
    )


def begin_trip_change_decision() -> Decide:
    """Check the trip is still as proposed against, keep what applying will replace, and mark it applying."""
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "pending")
        assert state is not None and change.trip_changes is not None
        if plan_version(state) != change.base_version:
            raise ChangeStale()
        before: dict[str, Any] = {}
        absent: list[str] = []
        for path in [*change.trip_changes.field_paths(), "updatedAt"]:
            present, value = _field(state.trip_doc, path)
            if present:
                before[path] = value
            else:
                absent.append(path)
        return Outcome(
            change=change.model_copy(update={"status": "applying"}),
            save_before=list(state.days),
            save_before_latest=state.latest,
            save_before_trip={"fields": before, "absent": [p for p in absent if p != "updatedAt"]},
            save_pool=True,
        )

    return decide


def finish_trip_change_decision(caller_uid: str) -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "applying")
        assert state is not None
        return Outcome(change=change.model_copy(update={
            "status": "applied", "applied_at": _now(), "applied_by": caller_uid, "after_version": plan_version(state)}))

    return decide


def roll_back_decision() -> Decide:
    """Writing or planning failed partway: put everything back and leave the change pending."""
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "applying")
        assert state is not None
        outcome = _put_back(change, state, same_time=True)
        # Putting it back is an edit too (it bumps the version), so the restored trip, though it reads as it did
        # before, has a new token: re-base the change on it, or it could never be applied again.
        restored = replace(state, latest=state.before_latest)
        outcome.change = change.model_copy(update={
            "status": "pending", "base_version": plan_version(restored, state.before, after_bump=True)})
        return outcome

    return decide


# Writes a settings change through the trip's own routes and plans it again (api/dependencies.get_trip_writer).
TripWriter = Callable[[str, TripFieldChanges], Awaitable[None]]


async def apply_trip_change(store: ChangeStore, trip_id: str, change_id: str, caller_uid: str,
                            write: TripWriter) -> ChangeSet:
    change = await run_in_threadpool(store.transact, trip_id, change_id, begin_trip_change_decision(),
                                     rec_ids=touched_places)
    assert change.trip_changes is not None
    try:
        await write(trip_id, change.trip_changes)
    except Exception:
        await run_in_threadpool(store.transact, trip_id, change_id, roll_back_decision(), rec_ids=touched_places)
        raise
    return await run_in_threadpool(store.transact, trip_id, change_id, finish_trip_change_decision(caller_uid),
                                   rec_ids=touched_places)


def _check_must_visit_undo(change: ChangeSet, state: PlanState, caller_uid: str) -> None:
    """Restoring the must-visit list must not add or drop a place someone else added (Story 13): only a member can
    change their own entries (the trip's owner, anyone's), and Undo changes them back the same way."""
    if change.trip_changes is None or change.trip_changes.must_visit is None:
        return
    members = must_visit_rules.members_map(state.trip_doc)
    now = {must_visit_rules.entry_place_id(e): e for e in state.trip_doc.get("mustVisit") or []}
    saved = ((state.before_trip or {}).get("fields") or {}).get("mustVisit") or []
    before = {must_visit_rules.entry_place_id(e): e for e in saved}
    differing = [e for place_id, e in now.items() if place_id not in before]
    differing += [e for place_id, e in before.items() if place_id not in now]
    for entry in differing:
        if not must_visit_rules.can_remove(entry, members, caller_uid):
            raise ChangeStale(f"Undoing this would change {entry.get('name', 'a place')}, a must-visit place someone "
                              "else added, so it wasn't undone. Only they or the trip's owner can change it.")


def undo_decision(caller_uid: str) -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "applied")
        assert state is not None
        if plan_version(state) != change.after_version:
            raise ChangeStale("The trip changed after this was applied, so undoing it would also undo the newer "
                              "changes. Undo those first, or change it back by hand.")
        _check_must_visit_undo(change, state, caller_uid)
        undone = change.model_copy(update={"status": "undone", "undone_at": _now(), "undone_by": caller_uid})
        if change.trip_changes is not None:
            outcome = _put_back(change, state, same_time=False)
            outcome.change = undone
            return outcome
        current = {r.place_id: r for r in state.recs}
        restored = [
            current[s.place_id].model_copy(update={"status": s.status, "scheduled_date": s.scheduled_date})
            for s in change.before_recs if s.place_id in current
        ]
        return Outcome(change=undone, write_days=list(state.before), write_recs=restored,
                       trip_updates=undo_trip_updates(change, state))  # Story 12: the events it pinned come out

    return decide
