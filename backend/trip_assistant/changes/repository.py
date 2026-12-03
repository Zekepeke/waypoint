"""Storage for the assistant's change sets:

  trips/{tripId}/assistantChanges/{changeId}                 the ChangeSet (models.py), camelCase
  trips/{tripId}/assistantChanges/{changeId}/before/{date}   each day as it was before the change was applied (Undo)
  trips/{tripId}/assistantChanges/{changeId}/beforeState/trip     a settings change's trip fields before it, as stored
  trips/{tripId}/assistantChanges/{changeId}/beforeState/latest   generation/latest before it
  trips/{tripId}/assistantChanges/{changeId}/beforePool/{docId}   a settings change's place pool before it (each
                                                                 pool document as stored: chunks 0..7, photos)

A settings change plans the trip again, which replaces the whole pool: adding a destination brings in its places
(hundreds, offered under Additional Activities). Undo writes the pool back as it was, so none of them stay behind.

The days a change replaced are kept apart from it so a long trip's change stays far under Firestore's 1 MB document
limit. Applying, discarding and undoing a change each happen in one transaction that reads the change and the
plan, checks nothing moved on, and writes the change's new status together with the plan, so two clicks (or a
hand edit at the same moment) can't both win. Deleting the trip deletes these with it (recursive_delete).
"""

from __future__ import annotations

import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Any, Optional, Protocol

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.errors import ChangeNotFound, TripNotFound
from app.repositories import trip_history as history
from app.repositories import trip_versions as versions
from app.repositories.trips import TRIPS
from app.schemas.trips import TripOut
from recommendation_system.schemas import Day, Recommendation
from recommendation_system.storage.repository import (
    DAYS,
    GENERATION,
    LATEST,
    POOL,
    load_recommendations_by_id,
    queue_recommendations,
)
from trip_assistant.changes.models import ChangeSet

CHANGES = "assistantChanges"
BEFORE = "before"
BEFORE_STATE = "beforeState"
BEFORE_TRIP = "trip"
BEFORE_POOL = "beforePool"
# Outcome.trip_updates value for a field to remove (the trip didn't have it before the change).
DELETE = object()


@dataclass(frozen=True)
class PlanState:
    """The trip and its plan as one transaction read them."""

    trip: TripOut
    days: list[Day]  # sorted by date
    latest: Optional[dict[str, Any]]  # generation/latest, only when complete (as load_latest reads it)
    recs: list[Recommendation]  # just the recommendations the change touches
    before: list[Day]  # the change's stored before-days (empty until it's applied)
    trip_doc: dict[str, Any] = field(default_factory=dict)  # the trip document as stored (for the fields Undo restores)
    before_latest: Optional[dict[str, Any]] = None  # generation/latest as a settings change found it
    # The trip fields a settings change replaces, as stored: {"fields": {path: value}, "absent": [path, ...]}.
    before_trip: Optional[dict[str, Any]] = None
    # Whether the pool as a settings change found it was kept (changes applied before it was kept have none: their
    # Undo can only reset the statuses of the places it touched).
    has_before_pool: bool = False


@dataclass
class Outcome:
    """What a decision writes: the change with its new status, and the plan documents it changes."""

    change: ChangeSet
    write_days: list[Day] = field(default_factory=list)
    delete_days: list[date] = field(default_factory=list)
    write_recs: list[Recommendation] = field(default_factory=list)
    save_before: list[Day] = field(default_factory=list)
    # Field path -> value (or DELETE). updatedAt is set to now unless it's one of them.
    trip_updates: dict[str, Any] = field(default_factory=dict)
    save_before_latest: Optional[dict[str, Any]] = None
    save_before_trip: Optional[dict[str, Any]] = None
    write_latest: Optional[dict[str, Any]] = None
    save_pool: bool = False  # keep the trip's pool as it is now, for Undo
    restore_pool: bool = False  # put the kept pool back in place of the current one


Decide = Callable[[ChangeSet, Optional[PlanState]], Outcome]


def changes_trip(outcome: Outcome) -> bool:
    """Whether the outcome edits the trip or its plan (and so must bump the trip's version)."""
    return bool(outcome.write_days or outcome.delete_days or outcome.write_recs or outcome.trip_updates
                or outcome.write_latest is not None or outcome.restore_pool)


def acting_user(change: ChangeSet) -> Optional[str]:
    """Who the edit is for: whoever undid, applied or (for a rolled-back apply) proposed the change."""
    status = change.status
    if status == "undone":
        return change.undone_by or change.created_by
    if status == "applied":
        return change.applied_by or change.created_by
    return change.created_by
RecIds = Callable[[ChangeSet, Sequence[Day], Sequence[Day]], set[str]]


class ChangeStore(Protocol):
    def create(self, change: ChangeSet) -> None: ...

    def get(self, trip_id: str, change_id: str) -> Optional[ChangeSet]: ...

    def list_for_conversation(self, trip_id: str, conversation_id: str) -> list[ChangeSet]:
        """The conversation's change sets, oldest first."""
        ...

    def transact(self, trip_id: str, change_id: str, decide: Decide, *, rec_ids: Optional[RecIds] = None) -> ChangeSet:
        """In one transaction: read the change and, when `rec_ids` is given, the plan (the trip, its days, the
        generation record, the recommendations `rec_ids(change, days, before)` names, the stored before-days); call
        `decide` (which may run again if the transaction retries, so it must only compute); write its Outcome.
        Raises ChangeNotFound, or whatever `decide` raises, with nothing written."""
        ...


def _day_doc(day: Day) -> dict[str, Any]:
    return day.model_dump(by_alias=True, mode="json")


def _change_doc(change: ChangeSet) -> dict[str, Any]:
    return change.model_dump(by_alias=True, mode="json")


class FirestoreChangeStore:
    def __init__(self, db: FirestoreClient) -> None:
        self._db = db

    def _trip(self, trip_id: str) -> firestore.DocumentReference:
        return self._db.collection(TRIPS).document(trip_id)  # type: ignore[return-value]

    def _change(self, trip_id: str, change_id: str) -> firestore.DocumentReference:
        return self._trip(trip_id).collection(CHANGES).document(change_id)

    def create(self, change: ChangeSet) -> None:
        self._change(change.trip_id, change.id).set(_change_doc(change))

    def get(self, trip_id: str, change_id: str) -> Optional[ChangeSet]:
        snap = self._change(trip_id, change_id).get()
        return ChangeSet.model_validate(snap.to_dict()) if snap.exists else None

    def list_for_conversation(self, trip_id: str, conversation_id: str) -> list[ChangeSet]:
        query = self._trip(trip_id).collection(CHANGES).where(
            filter=FieldFilter("conversationId", "==", conversation_id))
        changes = [ChangeSet.model_validate(snap.to_dict()) for snap in query.stream()]
        return sorted(changes, key=lambda c: c.created_at)

    def transact(self, trip_id: str, change_id: str, decide: Decide, *, rec_ids: Optional[RecIds] = None) -> ChangeSet:
        trip_ref = self._trip(trip_id)
        change_ref = self._change(trip_id, change_id)

        @firestore.transactional
        def run(tx: firestore.Transaction) -> ChangeSet:
            snap = change_ref.get(transaction=tx)
            if not snap.exists:
                raise ChangeNotFound()
            change = ChangeSet.model_validate(snap.to_dict())
            state: Optional[PlanState] = None
            kept_pool: list[firestore.DocumentSnapshot] = []
            if rec_ids is not None:
                trip_snap = trip_ref.get(transaction=tx)
                if not trip_snap.exists:
                    raise TripNotFound()
                trip = TripOut.model_validate({**(trip_snap.to_dict() or {}), "id": trip_id})
                days = sorted((Day.model_validate(d.to_dict()) for d in trip_ref.collection(DAYS).stream(transaction=tx)),
                              key=lambda d: d.date)
                latest_snap = trip_ref.collection(GENERATION).document(LATEST).get(transaction=tx)
                raw_latest = latest_snap.to_dict() if latest_snap.exists else None
                latest = raw_latest if raw_latest is not None and raw_latest.get("status") == "complete" else None
                before_latest_snap = change_ref.collection(BEFORE_STATE).document(LATEST).get(transaction=tx)
                before_trip_snap = change_ref.collection(BEFORE_STATE).document(BEFORE_TRIP).get(transaction=tx)
                before = sorted((Day.model_validate(d.to_dict())
                                 for d in change_ref.collection(BEFORE).stream(transaction=tx)), key=lambda d: d.date)
                if change.trip_changes is not None:  # only a settings change keeps the pool
                    kept_pool = list(change_ref.collection(BEFORE_POOL).stream(transaction=tx))
                # Only the pool chunks those places are in (at most 8 reads), as part of this transaction.
                recs = load_recommendations_by_id(self._db, trip_id, rec_ids(change, days, before), tx)
                state = PlanState(trip=trip, days=days, latest=latest, recs=recs, before=before,
                                  trip_doc=trip_snap.to_dict() or {},
                                  before_latest=before_latest_snap.to_dict() if before_latest_snap.exists else None,
                                  before_trip=before_trip_snap.to_dict() if before_trip_snap.exists else None,
                                  has_before_pool=bool(kept_pool))
            outcome = decide(change, state)
            # The version this replaces, for the trip's history, read before any write like the pool below.
            previous = (history.read(tx, trip_ref, state.trip_doc)
                        if state is not None and changes_trip(outcome) else None)
            # The pool as it is now, read before any write (a transaction's reads come first).
            pool_now = (list(trip_ref.collection(POOL).stream(transaction=tx))
                        if outcome.save_pool or outcome.restore_pool else [])
            for day in outcome.write_days:
                tx.set(trip_ref.collection(DAYS).document(day.date.isoformat()), _day_doc(day))
            for gone in outcome.delete_days:
                tx.delete(trip_ref.collection(DAYS).document(gone.isoformat()))
            queue_recommendations(self._db, tx, trip_id, outcome.write_recs)
            for day in outcome.save_before:
                tx.set(change_ref.collection(BEFORE).document(day.date.isoformat()), _day_doc(day))
            if outcome.save_before_latest is not None:
                tx.set(change_ref.collection(BEFORE_STATE).document(LATEST), outcome.save_before_latest)
            if outcome.save_before_trip is not None:
                tx.set(change_ref.collection(BEFORE_STATE).document(BEFORE_TRIP), outcome.save_before_trip)
            if outcome.write_latest is not None:
                tx.set(trip_ref.collection(GENERATION).document(LATEST), outcome.write_latest)
            if outcome.save_pool:
                now_ids = {doc.id for doc in pool_now}
                for doc in pool_now:
                    tx.set(change_ref.collection(BEFORE_POOL).document(doc.id), doc.to_dict() or {})
                for stale in kept_pool:  # kept by an earlier Apply that was rolled back
                    if stale.id not in now_ids:
                        tx.delete(stale.reference)
            if outcome.restore_pool:
                kept_ids = {doc.id for doc in kept_pool}
                for doc in pool_now:
                    if doc.id not in kept_ids:
                        tx.delete(doc.reference)
                for doc in kept_pool:
                    tx.set(trip_ref.collection(POOL).document(doc.id), doc.to_dict() or {})
            if changes_trip(outcome):
                # The plan or the trip's fields changed: that is an edit like any other (Story 12), so bump the
                # version and live/state in this same transaction. (Marking a change "applying", discarding one
                # and the like write only the change, and don't.)
                assert state is not None and previous is not None
                previous.queue(tx)
                by = acting_user(outcome.change)
                labels = ({"undone": "Undid rebuilding a day", "applied": "Rebuilt a day"}
                          if outcome.change.kind == "regenerate_day" else
                          {"undone": "Undid an assistant change", "applied": "Applied an assistant change"})
                label = labels.get(outcome.change.status, "Put the trip back after an assistant change failed")
                edit = history.edit_fields(versions.stored_version(state.trip_doc) + 1, by, datetime.now(timezone.utc),
                                           label)
                versions.queue_bump(tx, trip_ref, state.trip_doc, by, {
                    **{path: firestore.DELETE_FIELD if value is DELETE else value
                       for path, value in outcome.trip_updates.items()}, **edit})
            tx.set(change_ref, _change_doc(outcome.change))
            return outcome.change

        return run(self._db.transaction())


class InMemoryChangeStore:
    """For tests: change sets and the trip's plan in memory, decided under one lock (the transaction)."""

    def __init__(self, trips: Optional[dict[str, TripOut]] = None) -> None:
        self.trips: dict[str, TripOut] = dict(trips or {})
        self.days: dict[str, dict[date, Day]] = {}
        self.latest: dict[str, dict[str, Any]] = {}
        self.recs: dict[str, dict[str, Recommendation]] = {}
        self.changes: dict[tuple[str, str], ChangeSet] = {}
        self.before: dict[tuple[str, str], dict[date, Day]] = {}
        self.before_latest: dict[tuple[str, str], dict[str, Any]] = {}
        self.before_trip: dict[tuple[str, str], dict[str, Any]] = {}
        self.before_pool: dict[tuple[str, str], dict[str, Recommendation]] = {}
        self._lock = threading.Lock()

    def seed(self, trip: TripOut, days: Sequence[Day], latest: Optional[dict[str, Any]],
             recs: Sequence[Recommendation]) -> None:
        self.trips[trip.id] = trip
        self.days[trip.id] = {d.date: d for d in days}
        if latest is not None:
            self.latest[trip.id] = latest
        self.recs[trip.id] = {r.place_id: r for r in recs}

    def plan(self, trip_id: str) -> list[Day]:
        return sorted(self.days.get(trip_id, {}).values(), key=lambda d: d.date)

    def create(self, change: ChangeSet) -> None:
        with self._lock:
            self.changes[(change.trip_id, change.id)] = change

    def get(self, trip_id: str, change_id: str) -> Optional[ChangeSet]:
        return self.changes.get((trip_id, change_id))

    def list_for_conversation(self, trip_id: str, conversation_id: str) -> list[ChangeSet]:
        found = [c for (t, _), c in self.changes.items() if t == trip_id and c.conversation_id == conversation_id]
        return sorted(found, key=lambda c: c.created_at)

    def transact(self, trip_id: str, change_id: str, decide: Decide, *, rec_ids: Optional[RecIds] = None) -> ChangeSet:
        with self._lock:
            change = self.changes.get((trip_id, change_id))
            if change is None:
                raise ChangeNotFound()
            state: Optional[PlanState] = None
            before = sorted(self.before.get((trip_id, change_id), {}).values(), key=lambda d: d.date)
            if rec_ids is not None:
                trip = self.trips.get(trip_id)
                if trip is None:
                    raise TripNotFound()
                days = self.plan(trip_id)
                stored = self.recs.get(trip_id, {})
                recs = [stored[pid] for pid in sorted(rec_ids(change, days, before)) if pid in stored]
                state = PlanState(trip=trip, days=days, latest=self.latest.get(trip_id), recs=recs, before=before,
                                  trip_doc=trip.model_dump(by_alias=True, mode="json"),
                                  before_latest=self.before_latest.get((trip_id, change_id)),
                                  before_trip=self.before_trip.get((trip_id, change_id)),
                                  has_before_pool=(trip_id, change_id) in self.before_pool)
            outcome = decide(change, state)
            if outcome.save_pool:
                self.before_pool[(trip_id, change_id)] = dict(self.recs.get(trip_id, {}))
            if outcome.restore_pool:
                self.recs[trip_id] = dict(self.before_pool[(trip_id, change_id)])
            plan = self.days.setdefault(trip_id, {})
            for day in outcome.write_days:
                plan[day.date] = day
            for gone in outcome.delete_days:
                plan.pop(gone, None)
            for rec in outcome.write_recs:
                self.recs.setdefault(trip_id, {})[rec.place_id] = rec
            for day in outcome.save_before:
                self.before.setdefault((trip_id, change_id), {})[day.date] = day
            if outcome.save_before_latest is not None:
                self.before_latest[(trip_id, change_id)] = outcome.save_before_latest
            if outcome.save_before_trip is not None:
                self.before_trip[(trip_id, change_id)] = outcome.save_before_trip
            if outcome.write_latest is not None:
                self.latest[trip_id] = outcome.write_latest
            if changes_trip(outcome):
                self.update_trip(trip_id, outcome.trip_updates, acting_user(outcome.change))
            self.changes[(trip_id, change_id)] = outcome.change
            return outcome.change

    def update_trip(self, trip_id: str, updates: dict[str, Any], updated_by: Optional[str] = None) -> None:
        """Write field paths ("preferences.budget") into the trip as an edit: updatedAt, and the version bump
        mutate_trip makes."""
        doc = self.trips[trip_id].model_dump(by_alias=True, mode="json")
        doc["updatedAt"] = datetime.now(timezone.utc).isoformat()
        doc["version"] = int(doc.get("version") or 0) + 1
        doc["updatedBy"] = updated_by
        for path, value in updates.items():
            *parents, leaf = path.split(".")
            node = doc
            for key in parents:
                node = node.setdefault(key, {})
            if value is DELETE:
                node.pop(leaf, None)
            else:
                node[leaf] = value
        self.trips[trip_id] = TripOut.model_validate(doc)
