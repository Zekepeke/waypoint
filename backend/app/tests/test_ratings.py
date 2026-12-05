"""Rating shared trips (app/services/ratings.py, GET/PUT /trips/{tripId}/rating)."""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.dependencies import get_db
from app.errors import RatingNotAllowed
from app.main import app
from app.repositories import trips as trips_repo
from app.schemas.trips import TripCreate, TripOut
from app.schemas.users import UserOut
from app.services import ratings
from app.tests.test_trips_api import _trip_doc, make_profile


@pytest.mark.parametrize(("stars", "ok"), [(1, True), (1.5, True), (4.5, True), (5, True), (0.5, False),
                                            (5.5, False), (3.3, False), (0, False)])
def test_ratings_are_1_to_5_in_half_stars(stars, ok):
    assert ratings.valid_stars(stars) is ok


def test_a_new_rating_adds_to_the_totals_and_a_changed_one_replaces_it():
    first = ratings.with_rating(ratings.Totals(0, 0), None, 4.0)
    assert (first.sum, first.count, first.average) == (4.0, 1, 4.0)
    second = ratings.with_rating(first, None, 3.5)
    assert (second.count, second.average) == (2, 3.8)  # 7.5 / 2 = 3.75
    changed = ratings.with_rating(second, 3.5, 5.0)  # the second traveler changes their mind
    assert (changed.sum, changed.count, changed.average) == (9.0, 2, 4.5)
    assert ratings.Totals(0, 0).average is None


def _trip(**extra) -> TripOut:
    return TripOut.model_validate({**_trip_doc("owner-1", is_public=True).to_dict.return_value, **extra})


@pytest.mark.parametrize(("uid", "trip", "message"), [
    ("guest", _trip(), "Sign in"),
    ("owner-1", _trip(), "on"),  # its own people don't rate it
    ("someone", _trip(isPublic=False, visibility="private"), "shared"),
])
def test_who_cant_rate(uid, trip, message):
    with pytest.raises(RatingNotAllowed, match=message):
        ratings.check_can_rate(trip, make_profile(uid=uid))


def test_anyone_else_signed_in_can_rate_a_shared_trip():
    ratings.check_can_rate(_trip(), make_profile(uid="someone"))


def _client_as(uid: str):
    db = MagicMock()
    db.collection.return_value.document.return_value.get.return_value = _trip_doc("owner-1", is_public=True)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid=uid)
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile(uid=uid)
    return TestClient(app), db


def test_a_rating_outside_1_to_5_in_half_stars_is_refused():
    client, _ = _client_as("someone")
    try:
        res = client.put("/trips/trip-1/rating", json={"stars": 4.25})
        assert res.status_code == 422 and res.json()["error"]["code"] == "RATING_INVALID"
    finally:
        app.dependency_overrides.clear()


def test_the_trips_owner_cant_rate_it():
    client, _ = _client_as("owner-1")
    try:
        res = client.put("/trips/trip-1/rating", json={"stars": 5})
        assert res.status_code == 403 and res.json()["error"]["code"] == "RATING_NOT_ALLOWED"
    finally:
        app.dependency_overrides.clear()


def test_rating_needs_signing_in():
    db = MagicMock()
    db.collection.return_value.document.return_value.get.return_value = _trip_doc("owner-1", is_public=True)
    app.dependency_overrides[get_db] = lambda: db
    try:
        assert TestClient(app).put("/trips/trip-1/rating", json={"stars": 5}).status_code == 401
    finally:
        app.dependency_overrides.clear()


def test_listings_show_the_average_and_count():
    from app.services.trips import browse_out

    listed = browse_out(_trip(ratingSum=13.5, ratingCount=3))
    assert (listed.rating_average, listed.rating_count) == (4.5, 3)
    assert browse_out(_trip()).rating_average is None


def test_rating_saves_the_totals_without_touching_version_or_updated_at(emulator_db, unique_uid):
    owner = UserOut(uid=unique_uid, username="o_" + unique_uid[-8:], email=f"{unique_uid}@example.com",
                    auth_provider="password", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    created = trips_repo.create_trip(emulator_db, caller=owner, payload=TripCreate.model_validate({
        "name": "Rome", "tripType": "destination", "startDate": date(2026, 11, 2).isoformat(),
        "endDate": date(2026, 11, 4).isoformat(), "isRoundTrip": False, "visibility": "public", "isPublic": True,
        "primaryDestination": "Rome", "stops": [{"placeId": "osm_R41485", "name": "Rome"}], "preferences": {"budget": 500},
    }))
    before = emulator_db.collection("trips").document(created.id).get().to_dict()
    ratings.rate(emulator_db, created, make_profile(uid="rater-1"), 4.0)
    totals = ratings.rate(emulator_db, created, make_profile(uid="rater-1"), 5.0)  # rated again: replaced
    after = emulator_db.collection("trips").document(created.id).get().to_dict()
    assert (totals.count, totals.average) == (1, 5.0)
    assert (after["version"], after["updatedAt"]) == (before["version"], before["updatedAt"])
    assert ratings.my_rating(emulator_db, created.id, "rater-1") == 5.0
