"""Shared must-visit places on the Firestore emulator (Story 13): adding, removing, the version bump, and what
happens to a member's places when they leave."""

from __future__ import annotations

from datetime import date, datetime, timezone

import pytest

from app.errors import MustVisitExists, MustVisitTooMany, NotYourMustVisit, TripConflict
from app.repositories import trip_membership, trips as trips_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import MustVisitPlace, TripCreate
from app.schemas.users import UserOut


def user(uid: str, name: str) -> UserOut:
    return UserOut(uid=uid, username=name, email=f"{uid}@example.com", auth_provider="password",
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


@pytest.fixture
def shared(emulator_db, unique_uid):
    """A trip with an owner and an editor; returns (trip, owner, editor)."""
    owner, editor = user(unique_uid, "owner_" + unique_uid[-6:]), user("ed-" + unique_uid, "editor_" + unique_uid[-6:])
    payload = TripCreate.model_validate({
        "name": "Rome", "tripType": "destination", "startDate": date(2026, 11, 2).isoformat(),
        "endDate": date(2026, 11, 4).isoformat(), "isRoundTrip": False, "visibility": "private",
        "primaryDestination": "Rome", "stops": [{"placeId": "osm_R41485", "name": "Rome"}],
        "preferences": {"budget": 1000},
        "mustVisit": [{"placeId": "osm_W1", "name": "Colosseum"}],
    })
    trip = trips_repo.create_trip(emulator_db, caller=owner, payload=payload)
    batch = emulator_db.batch()
    write_member_added(batch, emulator_db.collection("trips").document(trip.id), editor.uid,
                       {"userId": editor.uid, "username": editor.username, "role": "editor",
                        "joinedAt": datetime.now(timezone.utc)}, datetime.now(timezone.utc))
    batch.commit()
    return trips_repo.get_trip(emulator_db, trip.id), owner, editor


def doc(place_id: str, name: str, who: UserOut) -> dict:
    return trips_repo.must_visit_doc(MustVisitPlace(place_id=place_id, name=name), who, datetime.now(timezone.utc))


def test_create_trip_stamps_the_creator(shared):
    trip, owner, _ = shared
    entry = trip.must_visit[0]
    assert entry.added_by == owner.uid and entry.added_by_username == owner.username
    assert entry.id and entry.id != "osm_W1" and entry.added_at is not None


def test_adding_bumps_the_version_without_an_expected_version_and_returns_it(emulator_db, shared):
    trip, owner, editor = shared
    updated = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    assert updated.version == trip.version + 1 and updated.updated_by == editor.uid
    assert [m.name for m in updated.must_visit] == ["Colosseum", "Pantheon"]
    assert updated.must_visit[1].added_by == editor.uid
    live = emulator_db.collection("trips").document(trip.id).collection("live").document("state").get().to_dict()
    assert live["version"] == updated.version
    # The next edit with the returned version is not refused.
    assert trips_repo.set_name(emulator_db, trip.id, "Roma", updated.version, owner.uid).version == updated.version + 1


def test_the_same_place_twice_is_refused_naming_who_added_it(emulator_db, shared):
    trip, owner, editor = shared
    with pytest.raises(MustVisitExists, match=f"Already added by {owner.username}"):
        trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W1", "Colosseum", editor), editor.uid, 15)
    assert trips_repo.get_trip(emulator_db, trip.id).version == trip.version  # nothing written, nothing bumped


def test_the_list_is_capped(emulator_db, shared):
    trip, _, editor = shared
    with pytest.raises(MustVisitTooMany):
        trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 1)


def test_only_the_person_who_added_a_place_removes_it(emulator_db, shared):
    trip, owner, editor = shared
    mine = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    pantheon = mine.must_visit[1].id
    colosseum = trip.must_visit[0].id
    with pytest.raises(NotYourMustVisit):  # the owner's
        trips_repo.remove_must_visit(emulator_db, trip.id, colosseum, editor.uid)
    after = trips_repo.remove_must_visit(emulator_db, trip.id, pantheon, editor.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum"] and after.version == mine.version + 1
    again = trips_repo.remove_must_visit(emulator_db, trip.id, pantheon, editor.uid)  # already gone: fine
    assert [m.name for m in again.must_visit] == ["Colosseum"]


def test_the_owner_removes_anyones_place(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    after = trips_repo.remove_must_visit(emulator_db, trip.id, added.must_visit[1].id, owner.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum"]


def test_an_entry_stored_before_story_13_is_the_owners_and_still_works(emulator_db, shared):
    trip, owner, editor = shared
    emulator_db.collection("trips").document(trip.id).update(
        {"mustVisit": [{"placeId": "osm_W1", "name": "Colosseum", "types": []}]})  # no id, no addedBy
    old = trips_repo.get_trip(emulator_db, trip.id).must_visit[0]
    assert (old.id, old.added_by, old.added_by_username) == ("osm_W1", owner.uid, owner.username)
    with pytest.raises(NotYourMustVisit):
        trips_repo.remove_must_visit(emulator_db, trip.id, "osm_W1", editor.uid)
    assert trips_repo.remove_must_visit(emulator_db, trip.id, "osm_W1", owner.uid).must_visit == []


def test_put_lets_the_owner_drop_anyones_entry(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    after = trips_repo.set_must_visit(emulator_db, trip.id, ["osm_W1"], {}, owner.uid, added.version, 15)
    assert [m.name for m in after.must_visit] == ["Colosseum"]


def test_put_keeps_others_entries_and_refuses_to_drop_them(emulator_db, shared):
    trip, owner, editor = shared
    colosseum = trip.must_visit[0]
    with pytest.raises(NotYourMustVisit):
        trips_repo.set_must_visit(emulator_db, trip.id, [], {}, editor.uid, trip.version, 15)
    kept = trips_repo.set_must_visit(
        emulator_db, trip.id, ["osm_W1", "osm_W2"], {"osm_W2": doc("osm_W2", "Pantheon", editor)}, editor.uid,
        trip.version, 15)
    assert [m.added_by for m in kept.must_visit] == [owner.uid, editor.uid]
    assert kept.must_visit[0].id == colosseum.id
    with pytest.raises(TripConflict):
        trips_repo.set_must_visit(emulator_db, trip.id, ["osm_W1"], {}, owner.uid, trip.version, 15)


def test_removing_a_member_removes_their_places_in_the_same_write(emulator_db, shared):
    trip, owner, editor = shared
    trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    before = trips_repo.get_trip(emulator_db, trip.id)
    after = trips_repo.remove_trip_member(emulator_db, trip.id, editor.uid, owner.uid)
    assert editor.uid not in after.trip_members
    assert [m.name for m in after.must_visit] == ["Colosseum"]
    assert after.version == before.version + 1  # one write, one bump


def test_a_member_who_added_nothing_leaves_the_list_alone(emulator_db, shared):
    trip, owner, editor = shared
    after = trips_repo.remove_trip_member(emulator_db, trip.id, editor.uid, owner.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum"]


def test_an_owner_who_leaves_takes_their_places_including_old_ones(emulator_db, shared):
    trip, owner, editor = shared
    trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    emulator_db.collection("trips").document(trip.id).update({"mustVisit": [
        {"placeId": "osm_W1", "name": "Colosseum"},  # stored before Story 13: the owner's
        {"placeId": "osm_W2", "name": "Pantheon", "id": "p", "addedBy": editor.uid},
    ]})
    outcome, new_owner = trip_membership.leave_trip(emulator_db, trip.id, owner.uid)
    assert outcome == "ownership_transferred" and new_owner == editor.uid
    left = trips_repo.get_trip(emulator_db, trip.id)
    assert [m.name for m in left.must_visit] == ["Pantheon"]


# --- Places the group voted on (Story 41): only the owner removes them, and that is a veto ---


def group_doc(place_id: str, name: str, who: UserOut) -> dict:
    return {**doc(place_id, name, who), "addedByVote": True}


def vetoed(db, trip_id: str) -> set[str]:
    from app.repositories import suggestion_votes
    return suggestion_votes.read(db, trip_id).vetoed


def test_only_the_owner_removes_a_group_pick_and_it_is_vetoed(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, group_doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    pantheon = next(m for m in added.must_visit if m.place_id == "osm_W2")
    assert pantheon.added_by_vote is True

    with pytest.raises(NotYourMustVisit, match="picked by group vote"):  # not even the member whose vote decided it
        trips_repo.remove_must_visit(emulator_db, trip.id, pantheon.id, editor.uid)
    assert vetoed(emulator_db, trip.id) == set()

    after = trips_repo.remove_must_visit(emulator_db, trip.id, pantheon.id, owner.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum"]
    assert vetoed(emulator_db, trip.id) == {"osm_W2"}


def test_removing_a_hand_added_place_is_no_veto(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    trips_repo.remove_must_visit(emulator_db, trip.id, added.must_visit[1].id, owner.uid)
    assert vetoed(emulator_db, trip.id) == set()


def test_adding_a_vetoed_place_by_hand_lifts_the_veto(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, group_doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    trips_repo.remove_must_visit(emulator_db, trip.id, added.must_visit[1].id, owner.uid)
    assert vetoed(emulator_db, trip.id) == {"osm_W2"}

    trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    assert vetoed(emulator_db, trip.id) == set()


def test_put_vetoes_the_group_picks_the_owner_drops(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, group_doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    with pytest.raises(NotYourMustVisit):
        trips_repo.set_must_visit(emulator_db, trip.id, ["osm_W1"], {}, editor.uid, added.version, 15)
    trips_repo.set_must_visit(emulator_db, trip.id, ["osm_W1"], {}, owner.uid, added.version, 15)
    assert vetoed(emulator_db, trip.id) == {"osm_W2"}


def test_a_group_pick_dropping_below_a_majority_comes_off_without_a_veto(emulator_db, shared):
    trip, owner, editor = shared
    trips_repo.add_must_visit(emulator_db, trip.id, group_doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    after = trips_repo.remove_group_pick(emulator_db, trip.id, "osm_W2", editor.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum"]
    assert vetoed(emulator_db, trip.id) == set()


def test_remove_group_pick_leaves_the_same_place_added_by_hand(emulator_db, shared):
    trip, owner, editor = shared
    added = trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    after = trips_repo.remove_group_pick(emulator_db, trip.id, "osm_W2", editor.uid)
    assert [m.name for m in after.must_visit] == ["Colosseum", "Pantheon"]
    assert after.version == added.version + 1  # nothing to remove still moves the version: harmless


def test_a_group_pick_stays_when_the_member_whose_vote_decided_it_leaves(emulator_db, shared):
    trip, owner, editor = shared
    trips_repo.add_must_visit(emulator_db, trip.id, group_doc("osm_W2", "Pantheon", editor), editor.uid, 15)
    trips_repo.add_must_visit(emulator_db, trip.id, doc("osm_W3", "Trevi Fountain", editor), editor.uid, 15)
    trip_membership.leave_trip(emulator_db, trip.id, editor.uid)
    assert [m.name for m in trips_repo.get_trip(emulator_db, trip.id).must_visit] == ["Colosseum", "Pantheon"]
