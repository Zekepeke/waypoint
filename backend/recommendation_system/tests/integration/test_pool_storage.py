"""The place pool on the emulator: a generation writes 8 chunk documents instead of one per place, reads of the pool
cost at most 8 document reads, updates to places are transactional (none lost when two run at once), and a trip in
the old one-document-per-place layout reads as before and is copied into the pool. Needs the emulator:
firebase emulators:start --only firestore."""

import asyncio
import threading
import uuid
from collections.abc import Iterator
from typing import Any

import pytest
from google.cloud.firestore_v1 import base_document

from recommendation_system.api import service
from recommendation_system.storage import repository
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request


@pytest.fixture
def reads(monkeypatch: pytest.MonkeyPatch) -> Iterator[dict[str, int]]:
    """Documents read, as Firestore bills them: one per snapshot a get, stream or get_all returns."""
    count = {"n": 0}
    real = base_document.DocumentSnapshot.__init__

    def counting(self: Any, *args: Any, **kwargs: Any) -> None:
        count["n"] += 1
        real(self, *args, **kwargs)

    monkeypatch.setattr(base_document.DocumentSnapshot, "__init__", counting)
    yield count


def _generate(db: Any, config: Any, trip_id: str) -> Any:
    return asyncio.run(service.generate_for_trip(db, trip_id, make_request(), FakePlacesClient(config), config))


def test_a_generation_stores_the_pool_in_8_documents(emulator_db, config, reads):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    generated = _generate(emulator_db, config, trip_id)
    trip = emulator_db.collection("trips").document(trip_id)
    assert sorted(int(d.id) for d in trip.collection("pool").list_documents()) == list(range(8))
    assert list(trip.collection("recommendations").list_documents()) == []

    reads["n"] = 0
    recs = repository.load_recommendations(emulator_db, trip_id)
    assert len(recs) == generated.counts.total and reads["n"] <= 8
    reads["n"] = 0
    suggested = repository.load_recommendations(emulator_db, trip_id, "suggested")
    assert suggested and all(r.status == "suggested" for r in suggested) and reads["n"] <= 8
    reads["n"] = 0
    one = repository.load_recommendation(emulator_db, trip_id, recs[0].place_id)
    assert one == recs[0] and reads["n"] == 1


def test_a_plan_read_costs_a_handful_of_reads(emulator_db, config, reads):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    generated = _generate(emulator_db, config, trip_id)
    reads["n"] = 0
    plan = asyncio.run(service.get_plan_for_trip(emulator_db, trip_id))
    assert plan.days and plan.suggestions
    # generation/latest + the day documents + the pool: ~1,000 reads in the one-document-per-place layout.
    assert reads["n"] <= 1 + len(generated.days) + 8 + 8  # + a details fill, which reads the pool again


def test_place_updates_at_the_same_moment_are_all_kept(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    _generate(emulator_db, config, trip_id)
    recs = repository.load_recommendations(emulator_db, trip_id)
    by_chunk: dict[int, list[str]] = {}
    for rec in recs:
        if not rec.image_url and not rec.photo_checked:  # a place with its own photo keeps it
            by_chunk.setdefault(repository.chunk_of(rec.place_id), []).append(rec.place_id)
    first, second = next(ids for ids in by_chunk.values() if len(ids) >= 2)[:2]  # two places sharing a chunk
    start = threading.Barrier(2)

    def save(place_id: str, url: str) -> None:
        start.wait()
        repository.save_place_photos(emulator_db, trip_id, {place_id: repository.photo_fields(url, "c", "u")})

    threads = [threading.Thread(target=save, args=(first, "https://a")),
               threading.Thread(target=save, args=(second, "https://b"))]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    stored = {r.place_id: r for r in repository.load_recommendations(emulator_db, trip_id)}
    assert (stored[first].image_url, stored[second].image_url) == ("https://a", "https://b")


def test_a_trip_in_the_old_layout_reads_as_before_and_is_copied_into_the_pool(emulator_db, config, reads):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    _generate(emulator_db, config, trip_id)
    recs = repository.load_recommendations(emulator_db, trip_id)
    trip = emulator_db.collection("trips").document(trip_id)
    # Put it back in the layout trips had before the pool: one document per place, no chunks.
    for ref in trip.collection("pool").list_documents():
        ref.delete()
    batch = emulator_db.batch()
    for i, rec in enumerate(recs):
        batch.set(trip.collection("recommendations").document(rec.place_id), repository.recommendation_to_doc(rec))
        if i % 400 == 399:
            batch.commit()
            batch = emulator_db.batch()
    batch.commit()

    assert repository.load_recommendations(emulator_db, trip_id) == recs
    assert repository.load_recommendation(emulator_db, trip_id, recs[0].place_id) == recs[0]
    repository._migrations.submit(lambda: None).result()  # the copy runs after the read
    repository._migrations.shutdown(wait=True)
    repository._migrations = repository.ThreadPoolExecutor(max_workers=2, thread_name_prefix="pool-migration")

    assert sorted(int(d.id) for d in trip.collection("pool").list_documents()) == list(range(8))
    reads["n"] = 0
    assert repository.load_recommendations(emulator_db, trip_id) == recs
    assert reads["n"] <= 8


def test_a_plan_edit_moves_statuses_in_the_pool(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    generated = _generate(emulator_db, config, trip_id)
    from recommendation_system.schemas.plan_edit import PlanEditRequest

    day = generated.days[0]
    dropped = next(a for a in day.activities if a.place_id and not a.must_visit and not a.is_meal)
    edit = PlanEditRequest.model_validate({"days": [
        {"date": d.date.isoformat(), "activities": [
            {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time,
             "endTime": a.end_time}
            for a in d.activities if a is not dropped]}
        for d in generated.days]})

    def apply(transaction: Any) -> None:
        from recommendation_system.scheduling.edits import apply_plan_edits
        days, changed = apply_plan_edits(repository.load_days(emulator_db, trip_id, transaction),
                                         repository.load_recommendations(emulator_db, trip_id, None, transaction),
                                         edit, config)
        repository.queue_plan_edits(emulator_db, transaction, trip_id, days[:1], changed)

    from google.cloud import firestore
    firestore.transactional(apply)(emulator_db.transaction())
    stored = {r.place_id: r for r in repository.load_recommendations(emulator_db, trip_id)}
    assert stored[dropped.place_id].status == "suggested"
    assert dropped.place_id not in {a.place_id for a in repository.load_days(emulator_db, trip_id)[0].activities}
