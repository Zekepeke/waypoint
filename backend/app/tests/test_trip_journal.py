"""A trip's shared journal (app/services/trip_journal.py, /trips/{tripId}/journal): its members write short entries
about the trip, tagged with the day and place; nobody else sees them."""

from __future__ import annotations

import pytest

from app.errors import JournalEntryNotYours, NotAMember, TripNotFinished
from app.schemas.trips import AlbumLocation
from app.services import trip_journal
from app.tests.test_trip_album import FakeDb, _client, _trip, _user


@pytest.fixture(autouse=True)
def _clear_overrides():
    from app.dependencies import get_db, optional_profile, require_profile
    from app.main import app

    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def test_a_member_writes_an_entry_with_its_day_and_place():
    db = FakeDb()
    entry = trip_journal.add_entry(db, _trip(db), _user("friend"), "  Got lost in Alfama. Best mistake.  ", 2,
                                   AlbumLocation(name="Alfama", lat=38.71, lng=-9.13))
    assert (entry.text, entry.day, entry.location.name, entry.created_by) == (
        "Got lost in Alfama. Best mistake.", 2, "Alfama", "friend")
    assert [e.id for e in trip_journal.list_entries(db, "t1")] == [entry.id]


def test_entries_are_listed_by_day_then_oldest_first():
    db = FakeDb()
    trip = _trip(db)
    day2 = trip_journal.add_entry(db, trip, _user("owner"), "Sintra", 2, None)
    undated = trip_journal.add_entry(db, trip, _user("owner"), "Thoughts", None, None)
    day1 = trip_journal.add_entry(db, trip, _user("owner"), "Arrived", 1, None)
    assert [e.id for e in trip_journal.list_entries(db, "t1")] == [day1.id, day2.id, undated.id]


def test_a_day_outside_the_trip_is_left_off():
    db = FakeDb()
    assert trip_journal.add_entry(db, _trip(db), _user("owner"), "Later", 40, None).day is None


def test_only_the_people_on_a_finished_trip_write_in_it():
    db = FakeDb()
    with pytest.raises(NotAMember):
        trip_journal.add_entry(db, _trip(db, public=True), _user("stranger"), "Hi", None, None)
    with pytest.raises(TripNotFinished):
        trip_journal.add_entry(db, _trip(db, finished=False), _user("owner"), "Hi", None, None)


def test_whoever_wrote_it_or_the_owner_removes_an_entry():
    db = FakeDb()
    trip = _trip(db)
    owners = trip_journal.add_entry(db, trip, _user("owner"), "Mine", None, None)
    with pytest.raises(JournalEntryNotYours):
        trip_journal.remove_entry(db, trip, _user("friend"), owners.id)
    friends = trip_journal.add_entry(db, trip, _user("friend"), "Theirs", None, None)
    trip_journal.remove_entry(db, trip, _user("owner"), friends.id)
    trip_journal.remove_entry(db, trip, _user("owner"), owners.id)
    assert trip_journal.list_entries(db, "t1") == []


def test_through_the_api():
    db = FakeDb()
    _trip(db)
    client = _client(db, "friend")
    res = client.post("/trips/t1/journal", json={"text": "Pastéis at Belém", "day": 1,
                                                 "location": {"name": "Belém", "lat": 38.69, "lng": -9.21}})
    assert res.status_code == 201, res.text
    entry = res.json()
    assert client.get("/trips/t1/journal").json()["entries"][0]["id"] == entry["id"]
    assert client.post("/trips/t1/journal", json={"text": "   "}).status_code == 422  # nothing written
    assert client.post("/trips/t1/journal", json={"text": "x" * 2001}).status_code == 422
    stranger = _client(db, "stranger")
    assert stranger.get("/trips/t1/journal").status_code == 403
    assert stranger.delete(f"/trips/t1/journal/{entry['id']}").status_code == 403
    assert _client(db, "friend").delete(f"/trips/t1/journal/{entry['id']}").status_code == 204
