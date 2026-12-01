"""A traveler's Trip Wrapped is made once and kept (app/services/trip_wrapped.py, /trips/{tripId}/wrapped)."""

from __future__ import annotations

import pytest

from app.errors import NotAMember, TripNotFinished, WrappedSnapshotTooLarge
from app.services import trip_wrapped
from app.tests.test_trip_album import T0, FakeDb, _client, _trip, _user


def _ended(db: FakeDb):  # type: ignore[no-untyped-def]
    _trip(db)
    db.store["trips/t1"]["endedAt"] = T0
    from app.schemas.trips import TripOut

    return TripOut.model_validate(db.store["trips/t1"])


@pytest.fixture(autouse=True)
def _clear_overrides():
    from app.dependencies import get_db, optional_profile, require_profile
    from app.main import app

    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def test_the_first_wrapped_made_is_the_one_kept():
    db = FakeDb()
    trip = _ended(db)
    assert trip_wrapped.get_wrapped(db, trip, _user("owner")) is None
    first = trip_wrapped.save_wrapped(db, trip, _user("owner"), {"slides": ["a", "b"], "points": [[1, 2]]})
    again = trip_wrapped.save_wrapped(db, trip, _user("owner"), {"slides": ["c"]})
    assert again == first
    assert trip_wrapped.get_wrapped(db, trip, _user("owner"))["snapshot"] == {"slides": ["a", "b"], "points": [[1, 2]]}


def test_each_member_has_their_own():
    db = FakeDb()
    trip = _ended(db)
    trip_wrapped.save_wrapped(db, trip, _user("owner"), {"who": "owner"})
    assert trip_wrapped.get_wrapped(db, trip, _user("friend")) is None
    trip_wrapped.save_wrapped(db, trip, _user("friend"), {"who": "friend"})
    assert trip_wrapped.get_wrapped(db, trip, _user("owner"))["snapshot"] == {"who": "owner"}


def test_only_members_of_an_ended_trip_keep_one():
    db = FakeDb()
    with pytest.raises(TripNotFinished):
        trip_wrapped.save_wrapped(db, _trip(db), _user("owner"), {})
    trip = _ended(db)
    with pytest.raises(NotAMember):
        trip_wrapped.save_wrapped(db, trip, _user("stranger"), {})
    with pytest.raises(WrappedSnapshotTooLarge):
        trip_wrapped.save_wrapped(db, trip, _user("owner"), {"x": "y" * (trip_wrapped.MAX_SNAPSHOT_BYTES + 1)})


def test_through_the_api_even_though_the_trip_has_ended():
    db = FakeDb()
    _ended(db)
    client = _client(db, "friend")
    assert client.get("/trips/t1/wrapped").json() == {"snapshot": None, "generatedAt": None}
    res = client.put("/trips/t1/wrapped", json={"snapshot": {"slides": ["a"]}})
    assert res.status_code == 200, res.text
    assert res.json()["snapshot"] == {"slides": ["a"]} and res.json()["generatedAt"]
    assert client.put("/trips/t1/wrapped", json={"snapshot": {"slides": ["b"]}}).json()["snapshot"] == {"slides": ["a"]}
    assert client.get("/trips/t1/wrapped").json()["snapshot"] == {"slides": ["a"]}
    assert _client(db, "stranger").get("/trips/t1/wrapped").status_code == 403
