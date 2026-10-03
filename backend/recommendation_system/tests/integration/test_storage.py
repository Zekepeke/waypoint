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
