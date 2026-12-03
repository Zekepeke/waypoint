"""Story 12 against the Firestore emulator: a proposal with a replanned day and a pinned event is applied in one
transaction (days, place statuses, trip.pinnedItems, the version) and undone exactly. Skipped unless
FIRESTORE_EMULATOR_HOST is set:

  firebase emulators:start --only firestore --project demo-waypoint      (from the repo root)
  FIRESTORE_EMULATOR_HOST=127.0.0.1:8080 python -m pytest trip_assistant/tests/test_firestore_story12.py
"""

from __future__ import annotations

import asyncio
import json
import os
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from app.errors import ChangeStale
from app.repositories import trips as trips_repo
from recommendation_system.storage import repository as plan_repo
from trip_assistant.changes.repository import FirestoreChangeStore
from trip_assistant.changes.service import apply_decision, new_change_set, touched_places, undo_decision
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.types import ToolCall
from trip_assistant.tests.test_story12_proposals import HOTEL
from trip_assistant.tests.test_story12_tools import (  # noqa: F401 (the autouse fixture applies here too)
    CONFIG,
    FIXTURE_EVENT,
    REGISTRY,
    _generated,
    _latest,
    _trip,
    _trip_settings_unchanged,
    _with_fixture_events,
)
from trip_assistant.tools.registry import ToolContext


@pytest.fixture
def db() -> Iterator[firestore.Client]:
    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (start the Firestore emulator)")
    yield firestore.Client(project="demo-waypoint", credentials=AnonymousCredentials())


@pytest.fixture
def trip_id(db: firestore.Client) -> Iterator[str]:
    trip_id = "trip-" + uuid.uuid4().hex[:10]
    trip_ref = db.collection("trips").document(trip_id)
    trip = _trip(hotel_options=HOTEL).model_copy(update={"id": trip_id})
    trip_ref.set(trip.model_dump(by_alias=True, mode="json"))
    for day in _generated().days:
        trip_ref.collection("days").document(day.date.isoformat()).set(day.model_dump(by_alias=True, mode="json"))
    for rec in _generated().recommendations:
        trip_ref.collection("recommendations").document(rec.place_id).set(plan_repo.recommendation_to_doc(rec))
    trip_ref.collection("generation").document("latest").set(_latest())
    yield trip_id
    db.recursive_delete(trip_ref)


def _propose(db: firestore.Client, trip_id: str, monkeypatch: pytest.MonkeyPatch) -> str:
    """Redo day 3 and pin the fixture's symphony on day 2, proposed against the plan as the app reads it."""
    trip = trips_repo.get_trip(db, trip_id)
    assert trip is not None
    snapshot = build_snapshot(trip, plan_repo.load_days(db, trip_id), plan_repo.load_latest(db, trip_id))
    ctx = ToolContext(trip_id=trip_id, trip=trip, user_id="owner-1", db=db, snapshot=snapshot,
                      preloaded_places=[r.model_copy(deep=True) for r in _generated().recommendations])
    _with_fixture_events(ctx, monkeypatch)

    async def run() -> None:
        for name, args in (("find_events", {"day": 2}), ("replan_day", {"day": 3}),
                           ("propose_event", {"event_id": FIXTURE_EVENT})):
            result = await REGISTRY.dispatch(ToolCall(name, name, json.dumps(args)), ctx)
            assert result.ok and '"ok":false' not in result.content, result.content

    asyncio.run(run())
    change = new_change_set(ctx.change_draft, snapshot, "conv-1", "owner-1")
    FirestoreChangeStore(db).create(change)
    return change.id


def _plan(db: firestore.Client, trip_id: str) -> tuple[list[Any], dict[str, Any], dict[str, Any]]:
    days = [d.model_dump() for d in plan_repo.load_days(db, trip_id)]
    statuses = {r.place_id: (r.status, r.scheduled_date) for r in plan_repo.load_recommendations(db, trip_id)}
    trip = db.collection("trips").document(trip_id).get().to_dict() or {}
    return days, statuses, trip


def _untouched(trip: dict[str, Any]) -> dict[str, Any]:
    return {k: v for k, v in trip.items() if k not in ("version", "updatedAt", "updatedBy", "pinnedItems", "lastEdit")}


def test_apply_writes_everything_in_one_transaction_and_undo_restores_it(
        db: firestore.Client, trip_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    store = FirestoreChangeStore(db)
    days_before, statuses_before, trip_before = _plan(db, trip_id)
    change_id = _propose(db, trip_id, monkeypatch)
    change = store.get(trip_id, change_id)
    assert change is not None and change.replace_days and change.pin_items

    applied = store.transact(trip_id, change_id, apply_decision("owner-1", CONFIG), rec_ids=touched_places)
    days, statuses, trip = _plan(db, trip_id)
    assert trip["version"] == trip_before.get("version", 0) + 1
    by_date = {d["date"]: d for d in days}
    for previewed in change.replace_days:  # written exactly as previewed
        assert by_date[previewed.date] == previewed.model_dump()
    assert [p["sourceRef"]["id"] for p in trip["pinnedItems"]] == [FIXTURE_EVENT]
    planned = {a["place_id"] for d in days for a in d["activities"] if a["place_id"]}
    pushed_out = {pid for pid, (status, _) in statuses_before.items() if status == "scheduled" and pid not in planned}
    assert pushed_out and all(statuses[pid][0] == "suggested" for pid in pushed_out)
    assert _untouched(trip) == _untouched(trip_before)  # lodging (hotelOptions) and the rest as they were

    store.transact(trip_id, change_id, undo_decision("owner-1"), rec_ids=touched_places)
    days, statuses, trip = _plan(db, trip_id)
    assert days == days_before and statuses == statuses_before
    assert trip["pinnedItems"] == [] and _untouched(trip) == _untouched(trip_before)
    assert applied.status == "applied"


def test_apply_is_refused_with_nothing_written_when_the_trip_changed(
        db: firestore.Client, trip_id: str, monkeypatch: pytest.MonkeyPatch) -> None:
    store = FirestoreChangeStore(db)
    change_id = _propose(db, trip_id, monkeypatch)
    db.collection("trips").document(trip_id).update({"version": firestore.Increment(1)})  # someone else's edit
    days_before, statuses_before, trip_before = _plan(db, trip_id)
    with pytest.raises(ChangeStale):
        store.transact(trip_id, change_id, apply_decision("owner-1", CONFIG), rec_ids=touched_places)
    assert _plan(db, trip_id) == (days_before, statuses_before, trip_before)
