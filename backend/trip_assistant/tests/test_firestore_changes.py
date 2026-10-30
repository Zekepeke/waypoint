"""The Firestore change store against the emulator: Apply and Discard are one transaction each, read the plan the
way the app does, and write only what they should (skipped unless FIRESTORE_EMULATOR_HOST is set:
firebase emulators:start --only firestore)."""

import asyncio
import os
import uuid
from collections.abc import Iterator

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from app.errors import ChangeAlreadyDecided, ChangeStale
from app.repositories import trips as trips_repo
from recommendation_system.config import get_recommender_config
from recommendation_system.storage import repository as plan_repo
from trip_assistant.changes.repository import BEFORE, CHANGES, FirestoreChangeStore
from trip_assistant.changes.service import (
    apply_decision,
    discard_decision,
    new_change_set,
    touched_places,
    undo_decision,
)
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tools.registry import ToolContext
from trip_assistant.tools.write.plan import PlanOp, propose


@pytest.fixture
def db() -> Iterator[firestore.Client]:
    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (start the Firestore emulator)")
    yield firestore.Client(project="demo-waypoint", credentials=AnonymousCredentials())


@pytest.fixture
def trip_id(db: firestore.Client) -> Iterator[str]:
    trip_id = "trip-" + uuid.uuid4().hex[:10]
    trip_ref = db.collection("trips").document(trip_id)
    trip_ref.set(fx.trip().model_copy(update={"id": trip_id}).model_dump(by_alias=True, mode="json"))
    for day in fx.days():
        trip_ref.collection("days").document(day.date.isoformat()).set(day.model_dump(by_alias=True, mode="json"))
    for rec in fx.recommendations():
        trip_ref.collection("recommendations").document(rec.place_id).set(plan_repo.recommendation_to_doc(rec))
    trip_ref.collection("generation").document("latest").set(fx.latest())
    yield trip_id
    db.recursive_delete(trip_ref)


def _proposal(db: firestore.Client, trip_id: str, ops: list[PlanOp]) -> str:
    """A change proposed against the plan as the app reads it, saved as pending."""
    trip = trips_repo.get_trip(db, trip_id)
    assert trip is not None
    snapshot = build_snapshot(trip, plan_repo.load_days(db, trip_id), plan_repo.load_latest(db, trip_id))
    ctx = ToolContext(trip_id=trip_id, trip=trip, user_id="owner-1", db=db, snapshot=snapshot)
    out = asyncio.run(propose(ctx, ops))
    assert out["ok"] is True, out
    change = new_change_set(ctx.change_draft, snapshot, "conv-1", "owner-1")
    FirestoreChangeStore(db).create(change)
    return change.id


def test_apply_writes_the_days_and_statuses_and_keeps_the_old_days(db: firestore.Client, trip_id: str) -> None:
    store = FirestoreChangeStore(db)
    change_id = _proposal(db, trip_id, [PlanOp(op="replace", stop="Musée Rodin", new_place="Sainte-Chapelle")])
    applied = store.transact(trip_id, change_id, apply_decision("owner-1", get_recommender_config()),
                             rec_ids=touched_places)
    assert applied.status == "applied" and applied.after_version

    days = plan_repo.load_days(db, trip_id)
    assert [a.name for a in days[2].activities] == ["Sainte-Chapelle"]
    assert [a.name for a in days[0].activities] == ["Louvre Museum", "Bistro Lunch", "Musée d'Orsay"]
    statuses = {r.place_id: r.status for r in plan_repo.load_recommendations(db, trip_id)}
    assert statuses["p_sainte"] == "scheduled"
    assert [s.status for s in applied.before_recs if s.place_id == "p_sainte"] == ["suggested"]
    before = db.collection("trips").document(trip_id).collection(CHANGES).document(change_id).collection(BEFORE)
    assert [snap.id for snap in before.stream()] == ["2026-11-04"]
    assert store.list_for_conversation(trip_id, "conv-1")[0].status == "applied"

    with pytest.raises(ChangeAlreadyDecided):
        store.transact(trip_id, change_id, apply_decision("owner-1", get_recommender_config()), rec_ids=touched_places)


def test_a_hand_edit_after_the_proposal_makes_it_stale(db: firestore.Client, trip_id: str) -> None:
    store = FirestoreChangeStore(db)
    change_id = _proposal(db, trip_id, [PlanOp(op="remove", stop="Musée d'Orsay")])
    day3 = fx.days()[2].model_copy(update={"activities": []})
    db.collection("trips").document(trip_id).collection("days").document("2026-11-04").set(
        day3.model_dump(by_alias=True, mode="json"))
    with pytest.raises(ChangeStale):
        store.transact(trip_id, change_id, apply_decision("owner-1", get_recommender_config()), rec_ids=touched_places)
    assert len(plan_repo.load_days(db, trip_id)[0].activities) == 3
    discarded = store.transact(trip_id, change_id, discard_decision())
    assert discarded.status == "discarded"


def test_undo_restores_the_days_and_statuses(db: firestore.Client, trip_id: str) -> None:
    store = FirestoreChangeStore(db)
    before = [d.model_dump() for d in plan_repo.load_days(db, trip_id)]
    change_id = _proposal(db, trip_id, [PlanOp(op="replace", stop="Musée Rodin", new_place="Sainte-Chapelle")])
    store.transact(trip_id, change_id, apply_decision("owner-1", get_recommender_config()), rec_ids=touched_places)
    undone = store.transact(trip_id, change_id, undo_decision("owner-1"), rec_ids=touched_places)
    assert undone.status == "undone"
    assert [d.model_dump() for d in plan_repo.load_days(db, trip_id)] == before
    statuses = {r.place_id: r.status for r in plan_repo.load_recommendations(db, trip_id)}
    assert statuses["p_sainte"] == "suggested"
