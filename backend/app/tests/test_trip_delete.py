from datetime import datetime, timezone

from app.repositories import trips as trips_repo


def _seed_trip(db, trip_id: str, owner: str) -> None:
    """A trip as the app leaves it: members plus what generation writes under it."""
    now = datetime.now(timezone.utc)
    trip = db.collection("trips").document(trip_id)
    trip.set({"id": trip_id, "tripMembers": {owner: {"role": "owner", "joinedAt": now}}})
    trip.collection("members").document(owner).set({"userId": owner, "role": "owner", "joinedAt": now})
    for i in range(3):
        trip.collection("recommendations").document(f"place{i}").set({"placeId": f"place{i}"})
    trip.collection("days").document("2026-06-01").set({"date": "2026-06-01"})
    trip.collection("generation").document("latest").set({"status": "complete"})


def test_delete_trip_removes_every_subcollection(emulator_db, unique_uid):
    trip_id = "trip-" + unique_uid
    _seed_trip(emulator_db, trip_id, unique_uid)

    trips_repo.delete_trip(emulator_db, trip_id)

    trip = emulator_db.collection("trips").document(trip_id)
    assert not trip.get().exists
    for sub in ("members", "recommendations", "days", "generation"):
        assert list(trip.collection(sub).stream()) == [], sub


def test_delete_trip_leaves_other_trips_alone(emulator_db, unique_uid):
    mine, theirs = "trip-" + unique_uid, "other-" + unique_uid
    _seed_trip(emulator_db, mine, unique_uid)
    _seed_trip(emulator_db, theirs, "someone-else")

    trips_repo.delete_trip(emulator_db, mine)

    assert emulator_db.collection("trips").document(theirs).get().exists
    assert len(list(emulator_db.collection("trips").document(theirs).collection("recommendations").stream())) == 3


def test_delete_trip_twice_is_a_no_op(emulator_db, unique_uid):
    trip_id = "trip-" + unique_uid
    _seed_trip(emulator_db, trip_id, unique_uid)
    trips_repo.delete_trip(emulator_db, trip_id)
    trips_repo.delete_trip(emulator_db, trip_id)  # must not raise
