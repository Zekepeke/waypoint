"""Story 11 end to end: user search, invites, accept/decline, removal, the members list and account deletion.

Runs the real routes on the Firestore emulator (the `api` fixture), so the accept transaction, the
memberIds/tripMembers/members copies and the invite docs are all the real thing. Only login is faked."""

import asyncio
import time
from datetime import date, datetime, timedelta, timezone

import pytest

from app.repositories import trips as trips_repo
from app.repositories.member_records import write_member_added
from app.schemas.trips import TripCreate
from app.schemas.users import UserOut
from app.services import account_deletion, trips as trips_service
from app.tests.conftest import make_user

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def world(emulator_db, api, unique_uid):
    """Users and trips are namespaced per test: the emulator is shared across runs."""
    suffix = unique_uid[-8:]

    class World:
        db = emulator_db
        client = api
        sfx = suffix

        def user(self, name: str, username: str | None = None) -> str:
            """Create users/{uid}; the username defaults to `<name><suffix>` (see username())."""
            uid = f"{name}-{unique_uid}"
            emulator_db.collection("users").document(uid).set({
                "username": username or f"{name}{suffix}", "email": f"{name}@example.com", "authProvider": "password",
                "photoUrl": None, "createdAt": T0,
            })
            return uid

        def username(self, name: str) -> str:
            return f"{name}{suffix}"

        def trip(self, owner_uid: str, name: str = "Trip") -> str:
            owner = UserOut(uid=owner_uid, username="o", email="o@example.com", auth_provider="password", created_at=T0)
            payload = TripCreate(name=name, trip_type="destination", start_date=date(2026, 8, 1),
                                 end_date=date(2026, 8, 7), primary_destination="Rome", preferences={"budget": 1000})
            return trips_repo.create_trip(emulator_db, caller=owner, payload=payload).id

        def add_editor(self, trip_id: str, uid: str, joined_at: datetime | None = None) -> None:
            now = joined_at or datetime.now(timezone.utc)
            member = {"userId": uid, "username": uid, "role": "editor", "joinedAt": now, "sharingLocation": False,
                      "lastLatitude": None, "lastLongitude": None}
            batch = emulator_db.batch()
            write_member_added(batch, emulator_db.collection("trips").document(trip_id), uid, member, now)
            batch.commit()

        def as_(self, uid: str):
            api.as_user(make_user(uid))
            return api

        def raw(self, trip_id: str) -> dict:
            return emulator_db.collection("trips").document(trip_id).get().to_dict()

        def member_doc(self, trip_id: str, uid: str):
            return emulator_db.collection("trips").document(trip_id).collection("members").document(uid).get()

        def invite(self, trip_id: str, uid: str):
            return emulator_db.collection("invites").document(f"{trip_id}_{uid}").get()

    return World()


def error_code(res) -> str:
    return res.json()["error"]["code"]


# --- 1. search ---

def test_search_matches_prefix_ignores_case_and_leaves_out_me_and_members(world):
    prefix = f"pre{world.sfx}"  # unique to this test, so rows from other runs can't match
    owner = world.user("owner", username=prefix + "_me")
    member = world.user("mia", username=prefix + "_member")
    match = world.user("mike", username=prefix + "_match")
    trip = world.trip(owner)
    world.add_editor(trip, member)

    res = world.as_(owner).get(f"/users/search?q={prefix.upper()}&tripId={trip}")  # uppercase on purpose

    assert res.status_code == 200
    assert [(r["uid"], r["username"], r["invited"]) for r in res.json()] == [(match, prefix + "_match", False)]


def test_search_excludes_the_caller_even_without_a_trip(world):
    me = world.user("zed")
    res = world.as_(me).get(f"/users/search?q=zed{world.sfx}")
    assert res.status_code == 200
    assert res.json() == []


def test_search_marks_a_pending_invitee_and_returns_no_email(world):
    owner, invitee = world.user("owner"), world.user("lena")
    trip = world.trip(owner)
    client = world.as_(owner)
    assert client.post(f"/trips/{trip}/invites", json={"uid": invitee}).status_code == 201

    res = client.get(f"/users/search?q=lena{world.sfx}&tripId={trip}")

    assert res.json() == [{"uid": invitee, "username": world.username("lena"), "invited": True}]
    assert "email" not in res.text


def test_search_under_two_characters_is_400_query_too_short(world):
    res = world.as_(world.user("owner")).get("/users/search?q=a")
    assert res.status_code == 400
    assert error_code(res) == "query_too_short"


# --- 2. invite ---

def test_owner_can_invite_and_the_invite_is_pending(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner, "Rome")

    res = world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})

    assert res.status_code == 201
    body = res.json()
    assert (body["status"], body["tripName"], body["toUid"], body["fromUid"]) == ("pending", "Rome", invitee, owner)
    assert world.invite(trip, invitee).to_dict()["status"] == "pending"
    assert invitee not in world.raw(trip)["memberIds"]  # inviting adds nobody


def test_an_editor_cannot_invite(world):
    owner, editor, target = world.user("owner"), world.user("ed"), world.user("tim")
    trip = world.trip(owner)
    world.add_editor(trip, editor)

    res = world.as_(editor).post(f"/trips/{trip}/invites", json={"uid": target})

    assert (res.status_code, error_code(res)) == (403, "owner_only")


def test_a_non_member_cannot_invite(world):
    owner, stranger, target = world.user("owner"), world.user("sam"), world.user("tim")
    trip = world.trip(owner)

    res = world.as_(stranger).post(f"/trips/{trip}/invites", json={"uid": target})

    assert (res.status_code, error_code(res)) == (403, "not_a_member")


def test_inviting_yourself_or_an_existing_member_is_400(world):
    owner, editor = world.user("owner"), world.user("ed")
    trip = world.trip(owner)
    world.add_editor(trip, editor)
    client = world.as_(owner)

    me = client.post(f"/trips/{trip}/invites", json={"uid": owner})
    member = client.post(f"/trips/{trip}/invites", json={"uid": editor})

    assert (me.status_code, error_code(me)) == (400, "cannot_invite_self")
    assert (member.status_code, error_code(member)) == (400, "already_a_member")


def test_inviting_an_unknown_uid_is_404_user_not_found(world):
    owner = world.user("owner")
    trip = world.trip(owner)

    res = world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": "nobody-" + world.sfx})

    assert (res.status_code, error_code(res)) == (404, "user_not_found")


def test_inviting_again_after_a_decline_makes_the_invite_pending_again(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    invite_id = f"{trip}_{invitee}"
    world.as_(invitee).post(f"/invites/{invite_id}/decline")
    assert world.invite(trip, invitee).to_dict()["status"] == "declined"

    res = world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})

    assert res.status_code == 201
    doc = world.invite(trip, invitee).to_dict()
    assert (doc["status"], doc["respondedAt"]) == ("pending", None)
    pending = world.as_(invitee).get("/invites/me").json()
    assert [i["id"] for i in pending] == [invite_id]


# --- 3. accept ---

def test_accepting_makes_the_invitee_an_editor_in_every_copy(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    invite_id = f"{trip}_{invitee}"

    res = world.as_(invitee).post(f"/invites/{invite_id}/accept")

    assert res.status_code == 200
    assert res.json()["status"] == "accepted"
    data = world.raw(trip)
    assert data["tripMembers"][invitee]["role"] == "editor"
    assert data["tripMembers"][invitee]["joinedAt"] is not None
    assert "email" not in data["tripMembers"][invitee]
    assert invitee in data["memberIds"]
    doc = world.member_doc(trip, invitee)
    assert doc.exists
    assert doc.to_dict()["role"] == "editor"
    assert doc.to_dict()["joinedAt"] is not None
    assert world.invite(trip, invitee).to_dict()["status"] == "accepted"
    # and the trip is now in their My Trips
    assert trip in [t["id"] for t in world.as_(invitee).get("/trips").json()]


def test_someone_else_cannot_accept_my_invite(world):
    owner, invitee, other = world.user("owner"), world.user("ivy"), world.user("oz")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})

    res = world.as_(other).post(f"/invites/{trip}_{invitee}/accept")

    assert (res.status_code, error_code(res)) == (403, "invite_not_yours")
    assert other not in world.raw(trip)["memberIds"]
    assert world.invite(trip, invitee).to_dict()["status"] == "pending"


def test_accepting_bumps_the_trip_version_and_live_state_once(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    assert world.raw(trip)["version"] == 0  # an invite alone changes nothing on the trip

    world.as_(invitee).post(f"/invites/{trip}_{invitee}/accept")
    world.as_(invitee).post(f"/invites/{trip}_{invitee}/accept")  # again: not a second bump

    data = world.raw(trip)
    live = world.db.collection("trips").document(trip).collection("live").document("state").get().to_dict()
    assert data["version"] == 1 and data["updatedBy"] == invitee
    assert live["version"] == 1 and live["updatedBy"] == invitee


def test_accepting_twice_is_fine_and_adds_no_second_membership(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    client = world.as_(invitee)

    first = client.post(f"/invites/{trip}_{invitee}/accept")
    joined_at = world.raw(trip)["tripMembers"][invitee]["joinedAt"]
    second = client.post(f"/invites/{trip}_{invitee}/accept")

    assert (first.status_code, second.status_code) == (200, 200)
    data = world.raw(trip)
    assert data["memberIds"].count(invitee) == 1
    assert data["tripMembers"][invitee]["joinedAt"] == joined_at  # not rewritten


def test_accepting_for_a_deleted_trip_is_404_and_marks_the_invite_stale(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    world.db.collection("trips").document(trip).delete()

    res = world.as_(invitee).post(f"/invites/{trip}_{invitee}/accept")

    assert (res.status_code, error_code(res)) == (404, "TRIP_NOT_FOUND")
    assert world.invite(trip, invitee).to_dict()["status"] == "stale"
    assert world.as_(invitee).get("/invites/me").json() == []  # it left the inbox


def test_an_invite_cant_be_taken_up_once_the_trip_has_ended(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    world.db.collection("trips").document(trip).update({"endedAt": T0, "endedBy": owner})

    res = world.as_(invitee).post(f"/invites/{trip}_{invitee}/accept")

    assert (res.status_code, error_code(res)) == (409, "TRIP_ENDED")
    assert invitee not in world.raw(trip)["memberIds"]
    assert world.invite(trip, invitee).to_dict()["status"] == "stale"
    assert world.as_(invitee).get("/invites/me").json() == []  # it left the inbox


def test_accepting_an_unknown_invite_is_404(world):
    res = world.as_(world.user("ivy")).post("/invites/nope_nope/accept")
    assert (res.status_code, error_code(res)) == (404, "invite_not_found")


# --- 4. decline ---

def test_declining_marks_it_declined_and_changes_no_membership(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    before = world.raw(trip)["memberIds"]

    res = world.as_(invitee).post(f"/invites/{trip}_{invitee}/decline")

    assert res.status_code == 200
    assert res.json()["status"] == "declined"
    assert world.invite(trip, invitee).to_dict()["status"] == "declined"
    assert world.raw(trip)["memberIds"] == before
    assert invitee not in world.raw(trip)["tripMembers"]
    assert not world.member_doc(trip, invitee).exists


def test_declining_twice_is_fine(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    client = world.as_(invitee)

    first = client.post(f"/invites/{trip}_{invitee}/decline")
    second = client.post(f"/invites/{trip}_{invitee}/decline")

    assert (first.status_code, second.status_code) == (200, 200)
    assert second.json()["status"] == "declined"


# --- 5. remove ---

def test_owner_removes_an_editor_everywhere_and_the_editor_loses_access(world):
    owner, editor = world.user("owner"), world.user("ed")
    trip = world.trip(owner)
    world.add_editor(trip, editor)
    # a leftover invite doc for them (an accepted one stays behind after joining)
    world.db.collection("invites").document(f"{trip}_{editor}").set({
        "tripId": trip, "tripName": "Trip", "fromUid": owner, "fromUsername": "o", "toUid": editor,
        "toUsername": "ed", "status": "accepted", "createdAt": T0, "respondedAt": T0,
    })
    assert trip in [t["id"] for t in world.as_(editor).get("/trips").json()]

    res = world.as_(owner).delete(f"/trips/{trip}/members/{editor}")

    assert res.status_code == 200
    data = world.raw(trip)
    assert editor not in data["tripMembers"]
    assert editor not in data["memberIds"]
    assert not world.member_doc(trip, editor).exists
    assert not world.invite(trip, editor).exists
    removed = world.as_(editor)
    gone = removed.get(f"/trips/{trip}/members")
    assert (gone.status_code, error_code(gone)) == (403, "not_a_member")
    assert trip not in [t["id"] for t in removed.get("/trips").json()]


def test_a_non_owner_cannot_remove_someone_else(world):
    owner, editor, other = world.user("owner"), world.user("ed"), world.user("oz")
    trip = world.trip(owner)
    world.add_editor(trip, editor)
    world.add_editor(trip, other)

    res = world.as_(editor).delete(f"/trips/{trip}/members/{other}")

    assert (res.status_code, error_code(res)) == (403, "owner_only")
    assert other in world.raw(trip)["memberIds"]


def test_once_the_trip_has_ended_its_members_stay_but_anyone_can_leave(world):
    owner, editor, other = world.user("owner"), world.user("ed"), world.user("oz")
    trip = world.trip(owner)
    world.add_editor(trip, editor)
    world.add_editor(trip, other)
    world.db.collection("trips").document(trip).update({"endedAt": T0, "endedBy": owner})

    removed = world.as_(owner).delete(f"/trips/{trip}/members/{editor}")
    assert (removed.status_code, error_code(removed)) == (409, "TRIP_ENDED")
    assert editor in world.raw(trip)["memberIds"]
    # The ended-trip check (app/services/trip_ended.py) runs for signed-in requests, which carry the header (the
    # sign-in itself is overridden here).
    invited = world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": world.user("ivy")},
                                    headers={"Authorization": "Bearer test"})
    assert (invited.status_code, error_code(invited)) == (409, "TRIP_ENDED")

    left = world.as_(other).delete(f"/trips/{trip}/members/{other}")
    assert left.status_code == 200
    assert other not in world.raw(trip)["memberIds"]


def test_a_started_trip_still_takes_invites_and_removals(world):
    owner, editor, invitee = world.user("owner"), world.user("ed"), world.user("ivy")
    trip = world.trip(owner)
    world.add_editor(trip, editor)
    world.db.collection("trips").document(trip).update({"finishedAt": T0, "currentDay": 1, "completedDays": {}})

    assert world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee}).status_code == 201
    assert world.as_(invitee).post(f"/invites/{trip}_{invitee}/accept").status_code == 200
    assert world.as_(owner).delete(f"/trips/{trip}/members/{editor}").status_code == 200
    data = world.raw(trip)
    assert invitee in data["memberIds"] and editor not in data["memberIds"]


def test_removing_a_non_member_is_not_an_error_and_clears_their_invite(world):
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    client = world.as_(owner)
    client.post(f"/trips/{trip}/invites", json={"uid": invitee})
    assert world.invite(trip, invitee).exists

    res = client.delete(f"/trips/{trip}/members/{invitee}")
    again = client.delete(f"/trips/{trip}/members/{invitee}")

    assert (res.status_code, again.status_code) == (200, 200)
    assert not world.invite(trip, invitee).exists
    assert client.get(f"/trips/{trip}/members").json()["pendingInvites"] == []


# --- 7. create_trip with shared_user_ids ---

def test_create_trip_with_shared_user_ids_creates_pending_invites_not_members(world, monkeypatch):
    async def no_check(*args, **kwargs):
        return None
    monkeypatch.setattr(trips_service, "verify_destination_trip", no_check)
    owner_uid, friend = world.user("owner"), world.user("fay")
    owner = UserOut(uid=owner_uid, username=world.username("owner"), email="o@example.com",
                    auth_provider="password", created_at=T0)
    payload = TripCreate(name="Group trip", trip_type="destination", start_date=date(2026, 8, 1),
                         end_date=date(2026, 8, 7), primary_destination="Rome", preferences={"budget": 1000},
                         shared_user_ids=[friend, owner_uid, "ghost-" + world.sfx], image_url="https://example.com/x.jpg")

    loop = asyncio.new_event_loop()  # not asyncio.run(): that unsets the global loop other tests rely on
    try:
        trip = loop.run_until_complete(trips_service.create_trip(world.db, owner, payload))
    finally:
        loop.close()

    data = world.raw(trip.id)
    assert list(data["tripMembers"]) == [owner_uid]
    assert data["memberIds"] == [owner_uid]
    invite = world.invite(trip.id, friend).to_dict()
    assert (invite["status"], invite["fromUid"], invite["toUid"]) == ("pending", owner_uid, friend)
    assert not world.invite(trip.id, owner_uid).exists  # not invited to their own trip
    assert not world.invite(trip.id, "ghost-" + world.sfx).exists  # unknown users are skipped, not fatal


# --- 8. members list ---

def test_members_list_has_usernames_from_profiles_owner_first_no_email_and_pending(world):
    owner, editor, pending = world.user("owner"), world.user("ed"), world.user("pat")
    trip = world.trip(owner)
    world.add_editor(trip, editor, joined_at=T0)  # joined before the trip existed, yet the owner still comes first
    client = world.as_(owner)
    client.post(f"/trips/{trip}/invites", json={"uid": pending})

    res = client.get(f"/trips/{trip}/members")

    assert res.status_code == 200
    body = res.json()
    assert [m["uid"] for m in body["members"]] == [owner, editor]
    assert [m["role"] for m in body["members"]] == ["owner", "editor"]
    # the editor's stored username is just their uid (see add_editor); the list reads the profile instead
    assert [m["username"] for m in body["members"]] == [world.username("owner"), world.username("ed")]
    assert body["pendingInvites"] == [{"uid": pending, "username": world.username("pat")}]
    assert "email" not in res.text


def test_members_list_is_for_members_only(world):
    owner, stranger = world.user("owner"), world.user("sam")
    trip = world.trip(owner)

    res = world.as_(stranger).get(f"/trips/{trip}/members")

    assert (res.status_code, error_code(res)) == (403, "not_a_member")


# --- 6. account deletion with invites ---

def test_deleting_an_account_removes_its_invites_and_hands_the_trip_to_the_earliest_editor(world, monkeypatch):
    monkeypatch.setattr(account_deletion, "_delete_auth_user", lambda uid: True)
    owner, early, late = world.user("owner"), world.user("early"), world.user("late")
    sent_to, sender = world.user("ivy"), world.user("sue")
    trip = world.trip(owner)
    world.add_editor(trip, late, joined_at=datetime.now(timezone.utc))
    world.add_editor(trip, early, joined_at=datetime.now(timezone.utc) - timedelta(days=3))
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": sent_to})  # sent by the deleted user
    other_trip = world.trip(sender)
    world.as_(sender).post(f"/trips/{other_trip}/invites", json={"uid": owner})  # received by the deleted user
    assert world.invite(trip, sent_to).exists and world.invite(other_trip, owner).exists

    account_deletion.delete_account(world.db, make_user(owner, auth_time=int(time.time())))

    assert not world.invite(trip, sent_to).exists
    assert not world.invite(other_trip, owner).exists
    data = world.raw(trip)
    assert data["tripMembers"][early]["role"] == "owner"  # earliest joined, not the later editor
    assert data["tripMembers"][late]["role"] == "editor"
    assert owner not in data["tripMembers"]
    assert owner not in data["memberIds"]
    assert not world.member_doc(trip, owner).exists
    assert not world.db.collection("users").document(owner).get().exists


def test_deleting_an_account_twice_is_idempotent_with_invites(world, monkeypatch):
    monkeypatch.setattr(account_deletion, "_delete_auth_user", lambda uid: True)
    owner, invitee = world.user("owner"), world.user("ivy")
    trip = world.trip(owner)
    world.as_(owner).post(f"/trips/{trip}/invites", json={"uid": invitee})
    caller = make_user(invitee, auth_time=int(time.time()))

    account_deletion.delete_account(world.db, caller)
    account_deletion.delete_account(world.db, caller)

    assert not world.invite(trip, invitee).exists
