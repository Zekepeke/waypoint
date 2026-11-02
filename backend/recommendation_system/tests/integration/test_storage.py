"""Firestore round trips. Needs the emulator: firebase emulators:start --only firestore."""

import asyncio
import uuid

from recommendation_system.api import service
from recommendation_system.storage import repository
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request


def test_repository_round_trip(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    req = make_request()
    response = asyncio.run(service.generate_for_trip(emulator_db, trip_id, req, FakePlacesClient(config), config))

    latest = repository.load_latest(emulator_db, trip_id)
    assert latest["status"] == "complete"
    recs = repository.load_recommendations(emulator_db, trip_id)
    assert len(recs) == response.counts.total
    assert [d.date for d in repository.load_days(emulator_db, trip_id)] == [d.date for d in response.days]

    # Shorter re-plan from the stored pool removes the dropped day's doc.
    shorter = make_request(endDate="2026-11-03")
    again = asyncio.run(service.generate_for_trip(emulator_db, trip_id, shorter, FakePlacesClient(config), config))
    assert again.reused_search_pool is True
    assert len(repository.load_days(emulator_db, trip_id)) == 2


def test_found_photos_are_stored_with_the_trip_and_kept_on_replan(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    response = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(), FakePlacesClient(config), config))
    visit = next(a for d in response.days for a in d.activities if a.place_id and not a.image_url)
    other = next(a for d in response.days for a in d.activities if a.place_id and not a.image_url and a is not visit)
    repository.save_place_photos(emulator_db, trip_id, {
        visit.place_id: repository.photo_fields("https://img/x.jpg", "Someone · CC BY-SA", "https://c/x"),
        other.place_id: repository.photo_fields(None, None, None),
    })
    # Stored in pool/photos, not on the days: a full read of the pool lays them over its places and the visits.
    assert repository.load_days(emulator_db, trip_id)[0].model_dump() == response.days[0].model_dump()
    pool = repository.read_pool(emulator_db, trip_id)
    days = repository.load_days(emulator_db, trip_id)
    pool.apply_photos(days)
    stored = {a.place_id: a for d in days for a in d.activities if a.place_id}
    assert stored[visit.place_id].image_url == "https://img/x.jpg" and stored[visit.place_id].photo_checked
    assert stored[other.place_id].image_url is None and stored[other.place_id].photo_checked
    recs = {r.place_id: r for r in pool.places()}
    assert recs[visit.place_id].image_credit == "Someone · CC BY-SA"
    plan = asyncio.run(service.get_plan_for_trip(emulator_db, trip_id))
    assert next(a for d in plan.days for a in d.activities if a.place_id == visit.place_id).image_url == "https://img/x.jpg"

    # Re-planning from the stored search keeps them, folded into the new places (and the overlay cleared).
    again = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(endDate="2026-11-03"),
                                                  FakePlacesClient(config), config))
    assert again.reused_search_pool
    recs = {r.place_id: r for r in repository.read_pool(emulator_db, trip_id).places()}
    assert recs[visit.place_id].image_url == "https://img/x.jpg"
    overlay = emulator_db.collection("trips").document(trip_id).collection("pool").document("photos").get()
    assert not (overlay.to_dict() or {}).get("places")


def test_photo_batches_merge_into_one_overlay(emulator_db, config):
    """Batches stored one after another (or side by side) add to pool/photos rather than replacing it."""
    trip_id = "t-" + uuid.uuid4().hex[:10]
    response = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(), FakePlacesClient(config), config))
    ids = [a.place_id for d in response.days for a in d.activities if a.place_id and not a.image_url][:4]
    for pid in ids:
        repository.save_place_photos(emulator_db, trip_id, {pid: repository.photo_fields(f"https://img/{pid}.jpg", None, None)})
    recs = {r.place_id: r for r in repository.read_pool(emulator_db, trip_id).places()}
    assert [recs[pid].image_url for pid in ids] == [f"https://img/{pid}.jpg" for pid in ids]


def test_late_place_details_fill_only_what_is_missing(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    response = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(), FakePlacesClient(config), config))
    visit = next(a for d in response.days for a in d.activities if a.place_id)
    repository.save_place_details(emulator_db, trip_id, {
        visit.place_id: {"about": "Late paragraph.", "website": "https://late.example", "wikipediaUrl": None},
    })
    stored = {a.place_id: a for d in repository.load_days(emulator_db, trip_id) for a in d.activities if a.place_id}
    assert stored[visit.place_id].about == visit.about  # already had one: kept
    assert stored[visit.place_id].website == (visit.website or "https://late.example")


def _trip_doc(db, trip_id):
    db.collection("trips").document(trip_id).set({"id": trip_id, "version": 0})


def _unchanged_edit(days):
    from recommendation_system.schemas.plan_edit import PlanEditRequest

    return PlanEditRequest.model_validate({"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time, "endTime": a.end_time}
        for a in d.activities]} for d in days]})


def test_generating_bumps_the_trip_version_once_the_plan_is_saved(emulator_db, config):
    trip_id = "t-" + uuid.uuid4().hex[:10]
    _trip_doc(emulator_db, trip_id)
    asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(), FakePlacesClient(config), config,
                                          updated_by="u1"))
    trip = emulator_db.collection("trips").document(trip_id).get().to_dict()
    live = emulator_db.collection("trips").document(trip_id).collection("live").document("state").get().to_dict()
    assert trip["version"] == 1 and trip["updatedBy"] == "u1" and live["version"] == 1


def test_plan_edits_are_one_transaction_with_the_version_check(emulator_db, config):
    import pytest

    from app.errors import TripConflict

    trip_id = "t-" + uuid.uuid4().hex[:10]
    _trip_doc(emulator_db, trip_id)
    response = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(), FakePlacesClient(config), config))
    edit = _unchanged_edit(response.days)
    edit.days[0].activities.pop()  # drop a visit

    # Generating bumped the trip to version 1.
    days, version = service.save_plan_edits(emulator_db, trip_id, edit, config, expected_version=1, updated_by="u1")
    assert version == 2 and len(days[0].activities) == len(response.days[0].activities) - 1
    stored = repository.load_days(emulator_db, trip_id)
    assert len(stored[0].activities) == len(days[0].activities)

    # Someone who still sees version 1 can't overwrite it; nothing is written.
    again = _unchanged_edit(response.days)
    with pytest.raises(TripConflict) as conflict:
        service.save_plan_edits(emulator_db, trip_id, again, config, expected_version=1, updated_by="u2")
    assert conflict.value.current_version == 2
    assert len(repository.load_days(emulator_db, trip_id)[0].activities) == len(days[0].activities)
