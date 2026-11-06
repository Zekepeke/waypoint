"""The Firestore change store against the emulator: Apply and Discard are one transaction each, read the plan the
way the app does, and write only what they should (skipped unless FIRESTORE_EMULATOR_HOST is set:
firebase emulators:start --only firestore)."""

import asyncio
import os
import uuid
from collections.abc import Iterator
from datetime import timedelta

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from app.errors import ChangeAlreadyDecided, ChangeStale
from app.repositories import trips as trips_repo
from app.schemas.trips import DatesUpdate
from recommendation_system.api import router as plan_routes
from recommendation_system.config import get_recommender_config
from recommendation_system.storage import repository as plan_repo
from trip_assistant.changes.repository import BEFORE, CHANGES, FirestoreChangeStore
from trip_assistant.changes.models import TripFieldChanges
from trip_assistant.changes.service import (
    apply_decision,
    apply_trip_change,
    discard_decision,
    new_change_set,
    touched_places,
    undo_decision,
)
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import make_profile
from trip_assistant.tools.registry import ToolContext
from trip_assistant.tools.write.plan import PlanOp, propose
from trip_assistant.tools.write.trip import ProposeTripChange, TripChangeArgs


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
    assert _versions(db, trip_id) == (1, 1)  # applying is an edit: version bumped, live/state mirrored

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


async def _set_dates(db: firestore.Client, trip_id: str, changes: TripFieldChanges) -> None:
    """The dates route, as trip_assistant/changes/writer.py calls it: the trip as it is now, at its version."""
    trip = trips_repo.get_trip(db, trip_id)
    assert trip is not None and changes.start_date is not None and changes.end_date is not None
    await plan_routes.set_dates(DatesUpdate(start_date=changes.start_date, end_date=changes.end_date),
                                trip, trip.version, make_profile("owner-1"), db)


def _versions(db: firestore.Client, trip_id: str) -> tuple[int, int]:
    """The trip's version and the one on live/state, which clients watch."""
    trip_ref = db.collection("trips").document(trip_id)
    live = trip_ref.collection("live").document("state").get().to_dict() or {}
    return int((trip_ref.get().to_dict() or {}).get("version") or 0), int(live.get("version") or 0)


def _dates_change(db: firestore.Client, trip_id: str) -> str:
    trip = trips_repo.get_trip(db, trip_id)
    assert trip is not None
    snapshot = build_snapshot(trip, plan_repo.load_days(db, trip_id), plan_repo.load_latest(db, trip_id))
    ctx = ToolContext(trip_id=trip_id, trip=trip, user_id="owner-1", db=db, snapshot=snapshot,
                      preloaded_places=fx.recommendations())
    out = asyncio.run(ProposeTripChange().run(TripChangeArgs(shift_days=7), ctx))
    assert out["ok"] is True, out
    change = new_change_set(ctx.change_draft, snapshot, "conv-1", "owner-1")
    FirestoreChangeStore(db).create(change)
    return change.id


def test_a_settings_change_is_written_by_its_route_and_undone_exactly(db: firestore.Client, trip_id: str) -> None:
    store = FirestoreChangeStore(db)
    trip_ref = db.collection("trips").document(trip_id)
    before_doc = trip_ref.get().to_dict() or {}
    before_days = [d.model_dump() for d in plan_repo.load_days(db, trip_id)]
    change_id = _dates_change(db, trip_id)

    async def write(tid: str, changes: TripFieldChanges) -> None:
        assert changes.start_date is not None and changes.end_date is not None
        await _set_dates(db, tid, changes)
        # Planning again, as far as this test needs: the same days a week later.
        for day in plan_repo.load_days(db, tid):
            trip_ref.collection("days").document(day.date.isoformat()).delete()
            moved = day.model_copy(update={"date": day.date + timedelta(days=7)})
            trip_ref.collection("days").document(moved.date.isoformat()).set(moved.model_dump(by_alias=True, mode="json"))

    applied = asyncio.run(apply_trip_change(store, trip_id, change_id, "owner-1", write))
    assert applied.status == "applied"
    assert _versions(db, trip_id)[0] >= 1 and _versions(db, trip_id)[0] == _versions(db, trip_id)[1]
    assert (trip_ref.get().to_dict() or {})["startDate"] == "2026-11-09"
    assert plan_repo.load_days(db, trip_id)[0].date.isoformat() == "2026-11-09"

    version_applied = _versions(db, trip_id)[0]
    store.transact(trip_id, change_id, undo_decision("owner-1"), rec_ids=touched_places)
    assert _versions(db, trip_id) == (version_applied + 1, version_applied + 1)  # undoing is an edit too
    after_doc = trip_ref.get().to_dict() or {}
    assert (after_doc["startDate"], after_doc["endDate"]) == (before_doc["startDate"], before_doc["endDate"])
    assert [d.model_dump() for d in plan_repo.load_days(db, trip_id)] == before_days


def test_a_failed_settings_change_leaves_the_trip_as_it_was(db: firestore.Client, trip_id: str) -> None:
    store = FirestoreChangeStore(db)
    trip_ref = db.collection("trips").document(trip_id)
    before_doc = trip_ref.get().to_dict() or {}
    change_id = _dates_change(db, trip_id)

    async def write(tid: str, changes: TripFieldChanges) -> None:
        assert changes.start_date is not None and changes.end_date is not None
        await _set_dates(db, tid, changes)
        raise RuntimeError("planning failed")

    with pytest.raises(RuntimeError):
        asyncio.run(apply_trip_change(store, trip_id, change_id, "owner-1", write))
    after_doc = trip_ref.get().to_dict() or {}
    assert after_doc["startDate"] == before_doc["startDate"]
    assert store.get(trip_id, change_id).status == "pending"  # type: ignore[union-attr]
    # Putting it back is an edit (version bumped, live/state mirrored), so clients learn the trip moved...
    assert _versions(db, trip_id)[0] >= 2 and _versions(db, trip_id)[0] == _versions(db, trip_id)[1]

    # ...and the change is re-based on the restored trip, so it can be applied again.
    async def write_ok(tid: str, changes: TripFieldChanges) -> None:
        await _set_dates(db, tid, changes)

    retried = asyncio.run(apply_trip_change(store, trip_id, change_id, "owner-1", write_ok))
    assert retried.status == "applied"


def test_undoing_a_settings_change_puts_the_pool_back(db: firestore.Client, trip_id: str) -> None:
    """Planning again replaces the pool (a new destination's places arrive as suggestions); Undo writes back every
    pool document as it was, so none of them stay under Additional Activities."""
    plan_repo._migrate(db, trip_id, fx.recommendations())
    store = FirestoreChangeStore(db)
    trip_ref = db.collection("trips").document(trip_id)

    def pool_docs() -> dict[str, dict[str, object]]:
        return {snap.id: snap.to_dict() or {} for snap in trip_ref.collection("pool").stream()}

    before = pool_docs()
    before_places = sorted(r.place_id for r in plan_repo.read_pool(db, trip_id).places())
    change_id = _dates_change(db, trip_id)

    async def write(tid: str, changes: TripFieldChanges) -> None:
        await _set_dates(db, tid, changes)
        # Planning again: a whole new pool, with a place the trip didn't have and a photo overlay.
        first = fx.recommendations()[0]
        recs = [*fx.recommendations(), first.model_copy(update={"place_id": "p_uffizi", "name": "Uffizi Gallery",
                                                               "segment": "stop:1", "status": "suggested"})]
        for n, chunk in plan_repo._chunks(recs).items():
            plan_repo._pool_ref(db, tid, n).set(plan_repo._pack(chunk))
        trip_ref.collection("pool").document("photos").set({"p_uffizi": {"imageUrl": "https://x/u.jpg"}})

    asyncio.run(apply_trip_change(store, trip_id, change_id, "owner-1", write))
    assert "p_uffizi" in {r.place_id for r in plan_repo.read_pool(db, trip_id).places()}

    store.transact(trip_id, change_id, undo_decision("owner-1"), rec_ids=touched_places)
    assert pool_docs() == before  # the photos document the new plan added is gone too
    assert sorted(r.place_id for r in plan_repo.read_pool(db, trip_id).places()) == before_places


@pytest.mark.parametrize("pooled", [False, True])
def test_a_booking_at_a_new_place_joins_the_trip_on_apply_and_undoes(
        db: firestore.Client, trip_id: str, pooled: bool) -> None:
    """Story 10: a place the trip's data doesn't have is added to its places in Apply's own transaction, in either
    storage layout (a pool chunk it hashes to, or its own document), and Undo takes it off the itinerary."""
    if pooled:
        plan_repo._migrate(db, trip_id, fx.recommendations())
    store = FirestoreChangeStore(db)
    trip = trips_repo.get_trip(db, trip_id)
    assert trip is not None
    snapshot = build_snapshot(trip, plan_repo.load_days(db, trip_id), plan_repo.load_latest(db, trip_id))
    ctx = ToolContext(trip_id=trip_id, trip=trip, user_id="owner-1", db=db, snapshot=snapshot,
                      search_places=fx.search_places, load_place=fx.load_place)
    out = asyncio.run(propose(ctx, [PlanOp(op="book", new_place="Septime", day=2, start="20:30", end="22:00")]))
    assert out["ok"] is True, out
    change = new_change_set(ctx.change_draft, snapshot, "conv-1", "owner-1")
    assert [r.place_id for r in change.new_places] == ["osm_septime"]
    store.create(change)
    assert plan_repo.load_recommendation(db, trip_id, "osm_septime") is None

    store.transact(trip_id, change.id, apply_decision("owner-1", get_recommender_config()), rec_ids=touched_places)
    days = plan_repo.load_days(db, trip_id)
    assert [(a.name, a.start_time) for a in days[1].activities][-1] == ("Septime", "20:30")
    booked = plan_repo.load_recommendation(db, trip_id, "osm_septime")
    assert booked is not None and booked.status == "scheduled"
    assert len(plan_repo.load_recommendations(db, trip_id)) == len(fx.recommendations()) + 1

    store.transact(trip_id, change.id, undo_decision("owner-1"), rec_ids=touched_places)
    assert "Septime" not in [a.name for a in plan_repo.load_days(db, trip_id)[1].activities]
    after = plan_repo.load_recommendation(db, trip_id, "osm_septime")
    assert after is not None and after.status == "below_threshold"
