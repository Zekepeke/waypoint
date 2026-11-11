"""Optimistic concurrency on the Firestore emulator: the version check, the bump and the live/state mirror."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.errors import TripConflict, TripNotFound
from app.repositories import trip_versions as versions, trips as trips_repo
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut


@pytest.fixture
def trip(emulator_db, unique_uid):
    caller = UserOut(uid=unique_uid, username="v_" + unique_uid[-8:], email=f"{unique_uid}@example.com",
                     auth_provider="password", created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    payload = TripCreate.model_validate({
        "name": "Rome", "tripType": "destination", "startDate": date(2026, 11, 2).isoformat(),
        "endDate": date(2026, 11, 4).isoformat(), "isRoundTrip": False, "visibility": "private",
        "primaryDestination": "Rome", "stops": [{"placeId": "osm_R41485", "name": "Rome"}],
        "preferences": {"budget": 1000},
    })
    return trips_repo.create_trip(emulator_db, caller=caller, payload=payload), caller


def state(db, trip_id):
    snap = db.collection("trips").document(trip_id).collection("live").document("state").get()
    return snap.to_dict() if snap.exists else None


def test_a_new_trip_starts_at_version_0_with_live_state(emulator_db, trip):
    created, caller = trip
    assert created.version == 0 and created.updated_by == caller.uid
    assert state(emulator_db, created.id)["version"] == 0


def test_an_edit_at_the_current_version_bumps_it_on_the_trip_and_live_state(emulator_db, trip):
    created, caller = trip
    updated = trips_repo.set_name(emulator_db, created.id, "Roma", 0, caller.uid)
    assert updated.name == "Roma" and updated.version == 1 and updated.updated_by == caller.uid
    live = state(emulator_db, created.id)
    assert live["version"] == 1 and live["updatedBy"] == caller.uid and live["updatedAt"] is not None


def test_a_stale_edit_is_refused_and_changes_nothing(emulator_db, trip):
    created, caller = trip
    trips_repo.set_name(emulator_db, created.id, "First", 0, caller.uid)
    with pytest.raises(TripConflict) as conflict:
        trips_repo.set_name(emulator_db, created.id, "Second", 0, caller.uid)
    assert conflict.value.current_version == 1
    assert trips_repo.get_trip(emulator_db, created.id).name == "First"
    assert state(emulator_db, created.id)["version"] == 1


def test_a_trip_without_a_version_reads_as_0(emulator_db, trip):
    from google.cloud.firestore import DELETE_FIELD

    created, caller = trip
    emulator_db.collection("trips").document(created.id).update({"version": DELETE_FIELD, "updatedBy": DELETE_FIELD})
    assert trips_repo.get_trip(emulator_db, created.id).version == 0
    assert trips_repo.set_budget(emulator_db, created.id, 800, 0, caller.uid).version == 1


def test_every_trip_doc_edit_goes_through_the_check(emulator_db, trip):
    created, caller = trip
    edits = [
        lambda v: trips_repo.set_budget(emulator_db, created.id, 900, v, caller.uid),
        lambda v: trips_repo.set_dates(emulator_db, created.id, date(2026, 11, 3), date(2026, 11, 5), v, caller.uid),
        lambda v: trips_repo.set_preferences(emulator_db, created.id, {"pace": "relaxed"}, v, caller.uid),
        lambda v: trips_repo.set_excluded_locations(emulator_db, created.id, [], v, caller.uid),
        lambda v: trips_repo.set_must_visit(emulator_db, created.id, [], {}, caller.uid, v, 15),
    ]
    for version, edit in enumerate(edits):
        with pytest.raises(TripConflict):
            edit(version + 7)
        assert edit(version).version == version + 1


def test_removing_a_member_bumps_the_version_without_a_check(emulator_db, trip, unique_uid):
    from app.repositories.member_records import write_member_added

    created, caller = trip
    other = "other-" + unique_uid
    batch = emulator_db.batch()
    write_member_added(batch, emulator_db.collection("trips").document(created.id), other,
                       {"userId": other, "role": "editor", "joinedAt": datetime.now(timezone.utc)},
                       datetime.now(timezone.utc))
    batch.commit()
    removed = trips_repo.remove_trip_member(emulator_db, created.id, other, caller.uid)
    assert other not in removed.trip_members and removed.version == 1
    assert state(emulator_db, created.id)["version"] == 1


def test_bump_version_changes_only_the_version(emulator_db, trip):
    created, caller = trip
    assert versions.bump_version(emulator_db, created.id, caller.uid) == 1
    assert trips_repo.get_trip(emulator_db, created.id).name == "Rome"


def test_bump_version_writes_a_new_plans_styles_with_it(emulator_db, trip):
    created, caller = trip
    assert versions.bump_version(emulator_db, created.id, caller.uid, fields={"derivedStyles": ["museums"]}) == 1
    stored = trips_repo.get_trip(emulator_db, created.id)
    assert stored.derived_styles == ["museums"] and stored.name == "Rome"


def test_a_missing_trip_is_not_found(emulator_db):
    with pytest.raises(TripNotFound):
        versions.mutate_trip(emulator_db, "no-such-trip", 0, "u", lambda txn, ref, data: {})


# --- over HTTP, as the page calls it ---


@pytest.fixture
def http(api, emulator_db, trip):
    from app.tests.conftest import make_user

    created, caller = trip
    emulator_db.collection("users").document(caller.uid).set({
        "username": caller.username, "email": caller.email, "authProvider": "password", "photoUrl": None,
        "createdAt": datetime(2026, 1, 1, tzinfo=timezone.utc)})
    api.as_user(make_user(caller.uid))
    # optional_profile (reads) checks the bearer token itself, so the fake sign-in has to cover it too.
    from app import dependencies
    from app.main import app

    app.dependency_overrides[dependencies.optional_profile] = lambda: caller
    return api, created


def test_an_edit_without_expected_version_is_a_400(http):
    api, trip = http
    res = api.put(f"/trips/{trip.id}/name", json={"name": "No version"})
    assert res.status_code == 400
    assert res.json()["error"]["code"] == "expected_version_required"


def test_a_stale_edit_is_a_409_with_the_current_version_and_a_good_one_returns_the_new_version(http):
    api, trip = http
    ok = api.put(f"/trips/{trip.id}/name?expectedVersion=0", json={"name": "Roma"})
    assert ok.status_code == 200 and ok.json()["version"] == 1

    stale = api.put(f"/trips/{trip.id}/budget?expectedVersion=0", json={"budget": 900})
    assert stale.status_code == 409
    assert stale.json()["error"]["code"] == "trip_conflict"
    assert stale.json()["error"]["currentVersion"] == 1
    assert api.get(f"/trips/{trip.id}").json()["preferences"]["budget"] == 1000


def test_reads_report_the_version(http):
    api, trip = http
    api.put(f"/trips/{trip.id}/name?expectedVersion=0", json={"name": "Roma"})
    assert api.get(f"/trips/{trip.id}").json()["version"] == 1
