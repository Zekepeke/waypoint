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
    stored = {a.place_id: a for d in repository.load_days(emulator_db, trip_id) for a in d.activities if a.place_id}
    assert stored[visit.place_id].image_url == "https://img/x.jpg" and stored[visit.place_id].photo_checked
    assert stored[other.place_id].image_url is None and stored[other.place_id].photo_checked
    recs = {r.place_id: r for r in repository.load_recommendations(emulator_db, trip_id)}
    assert recs[visit.place_id].image_credit == "Someone · CC BY-SA"

    # Re-planning from the stored search keeps them.
    again = asyncio.run(service.generate_for_trip(emulator_db, trip_id, make_request(endDate="2026-11-03"),
                                                  FakePlacesClient(config), config))
    assert again.reused_search_pool
    recs = {r.place_id: r for r in repository.load_recommendations(emulator_db, trip_id)}
    assert recs[visit.place_id].image_url == "https://img/x.jpg"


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
