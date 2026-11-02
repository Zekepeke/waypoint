"""Live location sharing (story 38): PUT/DELETE /trips/{id}/location."""

from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.repositories import trip_membership
from app.repositories import trip_versions as versions
from app.schemas.users import UserOut

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)
NOW = datetime(2026, 6, 1, 12, 0, tzinfo=timezone.utc)


def make_profile(uid: str) -> UserOut:
    return UserOut(
        uid=uid,
        username=uid,
        email=f"{uid}@example.com",
        auth_provider="password",
        photo_url=None,
        created_at=T0,
    )


# --- Repository, against the Firestore emulator ---


def _member(role: str) -> dict:
    return {"role": role, "joinedAt": T0, "sharingLocation": False, "lastLatitude": None, "lastLongitude": None}


def seed_trip(db, trip_id: str, members: dict[str, str]) -> None:
    trip = db.collection("trips").document(trip_id)
    trip.set({"id": trip_id, "name": trip_id, "tripMembers": {uid: _member(role) for uid, role in members.items()}})
    for uid, role in members.items():
        trip.collection("members").document(uid).set({"userId": uid, "username": uid, "role": role, "joinedAt": T0})


def share(db, trip_id: str, uid: str, lat: float = 41.39, lng: float = 2.17):
    return trip_membership.set_member_location(
        db, trip_id, uid, latitude=lat, longitude=lng, accuracy=12.5, updated_at=NOW
    )


@pytest.fixture
def ids(unique_uid):
    class Ids:
        owner = "owner-" + unique_uid
        viewer = "viewer-" + unique_uid
        stranger = "stranger-" + unique_uid
        trip = "loc-" + unique_uid
    return Ids()


def test_sharing_stores_position_on_member_doc_only(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.viewer: "viewer"})

    assert share(emulator_db, ids.trip, ids.viewer) == "saved"

    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert trip["tripMembers"][ids.viewer]["sharingLocation"] is True
    # The trip doc is readable by anyone who can view the trip: no coordinates there.
    assert trip["tripMembers"][ids.viewer]["lastLatitude"] is None
    assert trip["tripMembers"][ids.owner]["sharingLocation"] is False

    member = emulator_db.collection("trips").document(ids.trip).collection("members").document(ids.viewer).get().to_dict()
    assert member["sharingLocation"] is True
    assert (member["lastLatitude"], member["lastLongitude"], member["locationAccuracy"]) == (41.39, 2.17, 12.5)
    assert member["locationUpdatedAt"] == NOW
    assert member["role"] == "viewer"  # merged, not overwritten


def test_later_updates_move_the_position(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    share(emulator_db, ids.trip, ids.owner)

    assert share(emulator_db, ids.trip, ids.owner, lat=40.0, lng=-3.7) == "saved"

    member = emulator_db.collection("trips").document(ids.trip).collection("members").document(ids.owner).get().to_dict()
    assert (member["lastLatitude"], member["lastLongitude"]) == (40.0, -3.7)


def test_stop_sharing_clears_position_and_flag(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    share(emulator_db, ids.trip, ids.owner)

    assert trip_membership.clear_member_location(emulator_db, ids.trip, ids.owner) == "saved"

    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert trip["tripMembers"][ids.owner]["sharingLocation"] is False
    member = emulator_db.collection("trips").document(ids.trip).collection("members").document(ids.owner).get().to_dict()
    assert member["sharingLocation"] is False
    assert member["lastLatitude"] is None and member["lastLongitude"] is None
    assert member["locationAccuracy"] is None and member["locationUpdatedAt"] is None


def test_non_member_cannot_share_and_nothing_is_written(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})

    assert share(emulator_db, ids.trip, ids.stranger) == "not_a_member"

    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert set(trip["tripMembers"]) == {ids.owner}
    assert not emulator_db.collection("trips").document(ids.trip).collection("members").document(ids.stranger).get().exists


def test_removed_member_is_not_brought_back(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.viewer: "viewer"})
    share(emulator_db, ids.trip, ids.viewer)
    trip_membership.leave_trip(emulator_db, ids.trip, ids.viewer)

    assert share(emulator_db, ids.trip, ids.viewer) == "not_a_member"
    assert trip_membership.clear_member_location(emulator_db, ids.trip, ids.viewer) == "not_a_member"

    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert set(trip["tripMembers"]) == {ids.owner}


def test_missing_trip(emulator_db, ids):
    assert share(emulator_db, ids.trip, ids.owner) == "trip_not_found"


# --- API: status codes and validation, with the repository stubbed ---


@pytest.fixture
def client(monkeypatch):
    user = make_profile("uid-loc")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: MagicMock()
    yield TestClient(app)
    app.dependency_overrides.clear()


def _outcome(monkeypatch, name: str, outcome: str) -> list[dict]:
    calls: list[dict] = []

    def fake(db, trip_id, uid, **kwargs):
        calls.append({"trip_id": trip_id, "uid": uid, **kwargs})
        return outcome

    monkeypatch.setattr(trip_membership, name, fake)
    return calls


def test_put_location_returns_stored_position(client, monkeypatch):
    calls = _outcome(monkeypatch, "set_member_location", "saved")

    res = client.put("/trips/t1/location", json={"latitude": 41.39, "longitude": 2.17, "accuracy": 8})

    assert res.status_code == 200
    body = res.json()
    assert body["userId"] == "uid-loc"
    assert (body["latitude"], body["longitude"], body["accuracy"]) == (41.39, 2.17, 8)
    assert "updatedAt" in body
    assert calls[0]["trip_id"] == "t1" and calls[0]["uid"] == "uid-loc"


@pytest.mark.parametrize("outcome,status", [("not_a_member", 403), ("trip_not_found", 404)])
def test_put_location_errors(client, monkeypatch, outcome, status):
    _outcome(monkeypatch, "set_member_location", outcome)
    assert client.put("/trips/t1/location", json={"latitude": 1, "longitude": 2}).status_code == status


@pytest.mark.parametrize("body", [
    {"latitude": 91, "longitude": 0},
    {"latitude": 0, "longitude": -181},
    {"latitude": 0, "longitude": 0, "accuracy": -1},
    {"longitude": 0},
])
def test_put_location_rejects_bad_coordinates(client, monkeypatch, body):
    calls = _outcome(monkeypatch, "set_member_location", "saved")
    assert client.put("/trips/t1/location", json=body).status_code == 422
    assert calls == []


def test_put_location_is_rate_limited(client, monkeypatch):
    from app.config import get_settings

    _outcome(monkeypatch, "set_member_location", "saved")
    limit = get_settings().location_updates_per_minute
    for _ in range(limit):
        assert client.put("/trips/t1/location", json={"latitude": 1, "longitude": 2}).status_code == 200
    assert client.put("/trips/t1/location", json={"latitude": 1, "longitude": 2}).status_code == 429


def test_delete_location(client, monkeypatch):
    calls = _outcome(monkeypatch, "clear_member_location", "saved")
    res = client.delete("/trips/t1/location")
    assert res.status_code == 204
    assert calls == [{"trip_id": "t1", "uid": "uid-loc"}]


@pytest.mark.parametrize("outcome,status", [("not_a_member", 403), ("trip_not_found", 404)])
def test_delete_location_errors(client, monkeypatch, outcome, status):
    _outcome(monkeypatch, "clear_member_location", outcome)
    assert client.delete("/trips/t1/location").status_code == status


def test_location_requires_sign_in():
    client = TestClient(app)
    assert client.put("/trips/t1/location", json={"latitude": 1, "longitude": 2}).status_code == 401
    assert client.delete("/trips/t1/location").status_code == 401


# --- Reading everyone's shared locations ---


def test_shared_locations_lists_only_members_sharing_with_a_position(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.viewer: "viewer", ids.stranger: "editor"})
    share(emulator_db, ids.trip, ids.owner)
    share(emulator_db, ids.trip, ids.viewer)
    trip_membership.clear_member_location(emulator_db, ids.trip, ids.viewer)  # turned it off again
    # ids.stranger never shared

    docs = trip_membership.shared_locations(emulator_db, ids.trip)

    assert [d["userId"] for d in docs] == [ids.owner]
    assert (docs[0]["lastLatitude"], docs[0]["lastLongitude"]) == (41.39, 2.17)
    assert docs[0]["locationUpdatedAt"] == NOW


def test_shared_locations_keeps_old_positions(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    trip_membership.set_member_location(
        emulator_db, ids.trip, ids.owner, latitude=1.0, longitude=2.0, accuracy=None, updated_at=T0
    )
    docs = trip_membership.shared_locations(emulator_db, ids.trip)
    assert [d["locationUpdatedAt"] for d in docs] == [T0]


def _trip_with_members(*uids: str):
    from app.schemas.trips import TripMember, TripOut, TripPreferencesOut

    return TripOut(
        id="t1",
        name="Shared Trip",
        trip_type="destination",
        start_date=NOW.date(),
        end_date=NOW.date(),
        is_round_trip=False,
        visibility="public",
        destination_summary="Barcelona",
        preferences=TripPreferencesOut(budget=1000),
        trip_members={uid: TripMember(role="editor", joined_at=T0, username=f"name-{uid}") for uid in uids},
        created_at=T0,
        updated_at=T0,
    )


def test_get_locations_as_member(client, monkeypatch):
    from app.repositories import trips as trips_repo

    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip_with_members("uid-loc", "friend"))
    monkeypatch.setattr(trip_membership, "shared_locations", lambda db, trip_id: [
        {"userId": "friend", "lastLatitude": 41.4, "lastLongitude": 2.2, "locationAccuracy": 20.0, "locationUpdatedAt": NOW},
        # Removed from the trip, but their member doc is somehow still there: left out.
        {"userId": "gone", "lastLatitude": 1.0, "lastLongitude": 1.0, "locationUpdatedAt": NOW},
    ])

    res = client.get("/trips/t1/locations")

    assert res.status_code == 200
    assert res.json() == [{
        "userId": "friend",
        "username": "name-friend",
        "latitude": 41.4,
        "longitude": 2.2,
        "accuracy": 20.0,
        "updatedAt": NOW.isoformat().replace("+00:00", "Z"),
    }]


def test_get_locations_non_member_is_forbidden_even_on_public_trip(client, monkeypatch):
    from app.repositories import trips as trips_repo

    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: _trip_with_members("friend"))
    monkeypatch.setattr(trip_membership, "shared_locations", lambda db, trip_id: pytest.fail("must not read"))
    assert client.get("/trips/t1/locations").status_code == 403


def test_get_locations_missing_trip(client, monkeypatch):
    from app.repositories import trips as trips_repo

    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: None)
    assert client.get("/trips/t1/locations").status_code == 404


def test_get_locations_requires_sign_in():
    assert TestClient(app).get("/trips/t1/locations").status_code == 401


def _sharing(db, trip_id: str):
    return (db.collection("trips").document(trip_id).collection("live").document("state").get().to_dict() or {}).get(
        "sharing")


def test_live_state_counts_who_shares_without_bumping_the_version(emulator_db, ids):
    """Open planners poll shared positions only while live/state says someone shares (useTripLocations)."""
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.viewer: "viewer"})
    share(emulator_db, ids.trip, ids.owner)
    assert _sharing(emulator_db, ids.trip) == 1
    share(emulator_db, ids.trip, ids.viewer)
    share(emulator_db, ids.trip, ids.viewer, lat=40.0)  # a position update, not a toggle: nothing changes
    assert _sharing(emulator_db, ids.trip) == 2
    trip_membership.clear_member_location(emulator_db, ids.trip, ids.owner)
    assert _sharing(emulator_db, ids.trip) == 1
    trip_membership.clear_member_location(emulator_db, ids.trip, ids.viewer)
    assert _sharing(emulator_db, ids.trip) == 0
    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert not trip.get("version")  # sharing isn't an edit


def test_an_edit_keeps_the_sharing_count(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.viewer: "viewer"})
    share(emulator_db, ids.trip, ids.viewer)
    versions.bump_version(emulator_db, ids.trip, ids.owner)
    live = emulator_db.collection("trips").document(ids.trip).collection("live").document("state").get().to_dict()
    assert live["version"] == 1 and live["sharing"] == 1
