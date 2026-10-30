"""Turning a turn's draft into a pending change set, and the traveler's decisions on it: apply, discard or undo.

Applying a plan edit does what saving a hand edit does (apply_plan_edits on the stored plan, the same function
PUT /plan/days runs) inside one transaction that first checks the plan is still the one the change was made against.
It keeps the days it replaces and the recommendation statuses it moves, so Undo can put them back exactly. Undo
refuses once the trip has changed again since (a later edit would be silently thrown away).
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Optional

from app.errors import ChangeAlreadyDecided, ChangeStale, PlanEditInvalid
from recommendation_system.config import RecommenderConfig
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas import Day
from trip_assistant.changes.draft import ChangeDraft, build_preview
from trip_assistant.changes.models import ChangePreview, ChangeSet, RecStatus
from trip_assistant.changes.repository import Decide, Outcome, PlanState
from trip_assistant.context.snapshot import TripSnapshot, build_snapshot


def _now() -> datetime:
    return datetime.now(timezone.utc)


def new_change_set(draft: ChangeDraft, snapshot: TripSnapshot, conversation_id: str, created_by: str) -> ChangeSet:
    """The turn's draft as a pending change set, made against the plan the turn read."""
    plan_edit = draft.plan_edit()
    preview = build_preview(snapshot.days, draft.days) if draft.days is not None else ChangePreview()
    return ChangeSet(
        id=uuid.uuid4().hex,
        trip_id=snapshot.trip_id,
        conversation_id=conversation_id,
        created_by=created_by,
        created_at=_now(),
        base_version=snapshot.plan_version,
        summary=list(draft.summary),
        plan_edit=plan_edit,
        preview=preview,
    )


def plan_version(state: PlanState, days: Optional[Sequence[Day]] = None) -> str:
    return build_snapshot(state.trip, list(days if days is not None else state.days), state.latest).plan_version


def touched_places(change: ChangeSet, days: Sequence[Day], before: Sequence[Day]) -> set[str]:
    """Every place the plan has now, the change would place, or the change replaced: their statuses may move."""
    ids = {a.place_id for group in (days, before) for d in group for a in d.activities if a.place_id}
    if change.plan_edit is not None:
        ids |= {v.place_id for d in change.plan_edit.days for v in d.activities if v.place_id}
    return ids


def _require(change: ChangeSet, status: str) -> None:
    if change.status != status:
        raise ChangeAlreadyDecided()


def apply_decision(caller_uid: str, config: RecommenderConfig) -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "pending")
        assert state is not None
        if plan_version(state) != change.base_version:
            raise ChangeStale()
        if change.plan_edit is None:
            raise ChangeStale("This change has nothing left to apply. Ask the assistant again.")
        try:
            edited, moved = apply_plan_edits(state.days, state.recs, change.plan_edit, config)
        except PlanEditInvalid as exc:  # the plan is the same, so only the places' data can have changed
            raise ChangeStale(exc.message) from exc
        changed_dates = {d.date for d in build_preview(state.days, edited).days}
        old = {d.date: d for d in state.days}
        by_date = {d.date: d for d in edited}
        after_days = [by_date[d.date] if d.date in changed_dates else d for d in state.days]
        recs_before = {r.place_id: r for r in state.recs}
        return Outcome(
            change=change.model_copy(update={
                "status": "applied",
                "applied_at": _now(),
                "applied_by": caller_uid,
                "after_version": plan_version(state, after_days),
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


def undo_decision(caller_uid: str) -> Decide:
    def decide(change: ChangeSet, state: Optional[PlanState]) -> Outcome:
        _require(change, "applied")
        assert state is not None
        if plan_version(state) != change.after_version:
            raise ChangeStale("The trip changed after this was applied, so undoing it would also undo the newer "
                              "changes. Undo those first, or change it back by hand.")
        current = {r.place_id: r for r in state.recs}
        restored = [
            current[s.place_id].model_copy(update={"status": s.status, "scheduled_date": s.scheduled_date})
            for s in change.before_recs if s.place_id in current
        ]
        return Outcome(
            change=change.model_copy(update={"status": "undone", "undone_at": _now(), "undone_by": caller_uid}),
            write_days=list(state.before),
            write_recs=restored,
        )

    return decide
