"""Group votes on suggested activities (Story 41): GET/PUT /trips/{id}/suggestion-votes, and a suggestion that a
majority votes for going on the must-visit list."""

import asyncio
from datetime import datetime, timezone
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.errors import MustVisitExists, MustVisitNotFound, MustVisitOutsideTrip, PlacesUnavailable
from app.firebase import get_db
from app.main import app
from app.repositories import suggestion_votes, trips as trips_repo
from app.repositories.suggestion_votes import VoteResult
from app.schemas.trips import LatLngIn, MustVisitPlace, TripMember, TripOut, TripPreferencesOut
from app.schemas.users import UserOut
from recommendation_system.api import group_picks
from recommendation_system.api.dependencies import get_places_client
from recommendation_system.domain import LatLng, Place

T0 = datetime(2026, 1, 1, tzinfo=timezone.utc)


def make_profile(uid: str) -> UserOut:
    return UserOut(uid=uid, username=uid, email=f"{uid}@example.com", auth_provider="password", photo_url=None,
                   created_at=T0)


# --- Repository, against the Firestore emulator ---


def seed_trip(db, trip_id: str, members: dict[str, str]) -> None:
    db.collection("trips").document(trip_id).set({
        "id": trip_id,
        "name": trip_id,
        "version": 3,
        "tripMembers": {uid: {"role": role, "joinedAt": T0} for uid, role in members.items()},
    })


@pytest.fixture
def ids(unique_uid):
    class Ids:
        owner = "owner-" + unique_uid
        editor = "editor-" + unique_uid
        third = "third-" + unique_uid
        stranger = "stranger-" + unique_uid
        trip = "votes-" + unique_uid
    return Ids()


def test_members_vote_for_suggestions(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.editor: "editor"})

    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up").outcome == "saved"
    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "geo.1/2", "up").outcome == "saved"
    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "wd_Q1", "up").outcome == "saved"
    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "wd_Q1", "up").outcome == "saved"  # twice: one

    assert suggestion_votes.read(emulator_db, ids.trip).votes == {
        "wd_Q1": {ids.owner: "up", ids.editor: "up"},
        "geo.1/2": {ids.editor: "up"},
    }


def test_a_vote_returns_the_tally_after_it(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.editor: "editor", ids.third: "editor"})

    first = suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up")
    assert (first.voters, first.member_count, first.has_majority) == ([ids.owner], 3, False)

    second = suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "wd_Q1", "up")
    assert (sorted(second.voters), second.has_majority, second.picked_as) == (sorted([ids.owner, ids.editor]), True, None)

    back = suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "wd_Q1", None)
    assert (back.voters, back.has_majority) == ([ids.owner], False)


def test_picked_suggestions_are_remembered(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up")

    suggestion_votes.mark_picked(emulator_db, ids.trip, "wd_Q1", "osm_W42")

    assert suggestion_votes.read(emulator_db, ids.trip).picked == {"wd_Q1": "osm_W42"}
    assert suggestion_votes.read(emulator_db, ids.trip).votes == {"wd_Q1": {ids.owner: "up"}}  # votes kept
    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up").picked_as == "osm_W42"


def test_a_vote_on_a_vetoed_pick_says_so(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    suggestion_votes.mark_picked(emulator_db, ids.trip, "wd_Q1", "osm_W42")
    suggestion_votes.votes_ref(emulator_db.collection("trips").document(ids.trip)).set(
        {"vetoed": {"osm_W42": True}}, merge=True)

    result = suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up")

    assert (result.picked_as, result.vetoed, result.has_majority) == ("osm_W42", True, True)
    assert suggestion_votes.read(emulator_db, ids.trip).vetoed == {"osm_W42"}


def test_taking_a_vote_back(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner", ids.editor: "editor"})
    suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up")
    suggestion_votes.set_vote(emulator_db, ids.trip, ids.editor, "wd_Q1", "up")

    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", None).outcome == "saved"

    assert suggestion_votes.read(emulator_db, ids.trip).votes == {"wd_Q1": {ids.editor: "up"}}


def test_voting_does_not_bump_the_trip_version(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    suggestion_votes.set_vote(emulator_db, ids.trip, ids.owner, "wd_Q1", "up")
    trip = emulator_db.collection("trips").document(ids.trip).get().to_dict()
    assert trip["version"] == 3
    assert "suggestionVotes" not in trip and "votes" not in trip  # kept off the trip doc


def test_non_member_and_missing_trip(emulator_db, ids):
    seed_trip(emulator_db, ids.trip, {ids.owner: "owner"})
    assert suggestion_votes.set_vote(emulator_db, ids.trip, ids.stranger, "wd_Q1", "up").outcome == "not_a_member"
    assert suggestion_votes.set_vote(emulator_db, "missing-" + ids.trip, ids.owner, "wd_Q1", "up").outcome == "trip_not_found"
    assert suggestion_votes.read(emulator_db, ids.trip).votes == {}


# --- What counts as a majority ---


@pytest.mark.parametrize("voters,members,majority", [
    (1, 1, True), (1, 2, False), (2, 2, True), (2, 3, True), (2, 4, False), (3, 4, True), (0, 0, False),
])
def test_majority_is_more_than_half(voters, members, majority):
    result = VoteResult("saved", voters=[f"u{i}" for i in range(voters)], member_count=members)
    assert result.has_majority is majority


# --- Adding a majority's pick to the must-visit list (group_picks), with the place lookups stubbed ---


def _trip_with_members(*uids: str) -> TripOut:
    return TripOut(
        id="t1",
        name="Shared Trip",
        trip_type="destination",
        start_date=T0.date(),
        end_date=T0.date(),
        is_round_trip=False,
        visibility="public",
        destination_summary="Barcelona",
        preferences=TripPreferencesOut(budget=1000),
        trip_members={uid: TripMember(role="editor", joined_at=T0) for uid in uids},
        created_at=T0,
        updated_at=T0,
    )


SAGRADA = LatLng(41.4036, 2.1744)
MAJORITY = VoteResult("saved", voters=["uid-me", "friend"], member_count=3)
CONFIG = SimpleNamespace(must_visit=SimpleNamespace(max_places=10))


def _place(place_id: str, name: str, at: LatLng) -> Place:
    return Place(id=place_id, name=name, location=at)


class FakeClient:
    def __init__(self, results: list[Place]) -> None:
        self.results = results
        self.searches: list[str] = []

    async def search_places(self, query, bounds, near=None):
        self.searches.append(query)
        return self.results


@pytest.fixture
def picks(monkeypatch):
    """group_picks with the place lookups, Firestore writes and pending-save wait stubbed; records what it did."""
    state = SimpleNamespace(loaded=[], added=[], marked=[], load_error=None, add_error=None)

    async def fake_load(trip, places, client, config):
        state.loaded.append(places[0].place_id)
        if state.load_error and (state.load_error[0] is None or state.load_error[0] == places[0].place_id):
            raise state.load_error[1]
        p = places[0]
        return {p.place_id: MustVisitPlace(place_id=p.place_id, name=p.name, location=LatLngIn(lat=1, lng=2))}

    def fake_add(db, trip_id, doc, caller_uid, max_places):
        if state.add_error:
            raise state.add_error
        state.added.append(doc)
        trip = _trip_with_members("uid-me", "friend", "third")
        trip.must_visit = [MustVisitPlace(**{k: v for k, v in doc.items() if k not in ("addedByVote",)},
                                          added_by_vote=True)]
        return trip

    async def no_wait(trip_id):
        return False

    async def area(*args, **kwargs):
        return SimpleNamespace(search_bounds=lambda: None)

    monkeypatch.setattr(group_picks, "load_new_must_visits", fake_load)
    monkeypatch.setattr(group_picks, "build_trip_area", area)
    monkeypatch.setattr(group_picks, "trip_json_to_generate_request", lambda data: SimpleNamespace(
        trip_type="destination", stops=[], round_trip=False, preferences=SimpleNamespace(detour_km=0)))
    monkeypatch.setattr(group_picks.service, "wait_for_pending_save", no_wait)
    monkeypatch.setattr(trips_repo, "add_must_visit", fake_add)
    monkeypatch.setattr(suggestion_votes, "mark_picked", lambda db, trip_id, pid, mv: state.marked.append((pid, mv)))
    return state


def _with_must_visits(trip: TripOut, *place_ids: str) -> TripOut:
    trip.must_visit = [MustVisitPlace(place_id=p, name=p, added_by="friend") for p in place_ids]
    return trip


def _add(result, place_id, name="Sagrada Família", near=SAGRADA, client=None, trip=None):
    return asyncio.run(group_picks.add_if_majority(
        MagicMock(), trip or _trip_with_members("uid-me", "friend", "third"), make_profile("uid-me"), result, place_id,
        name, near, client or FakeClient([]), CONFIG))


def test_an_osm_suggestion_with_a_majority_is_added_by_its_own_id(picks):
    pick = _add(MAJORITY, "osm_W42")

    assert picks.loaded == ["osm_W42"]
    [doc] = picks.added
    assert (doc["placeId"], doc["addedBy"], doc["addedByVote"]) == ("osm_W42", "uid-me", True)
    assert picks.marked == [("osm_W42", "osm_W42")]
    assert pick.error is None and pick.added.place_id == "osm_W42" and pick.added.added_by_vote is True


def test_a_wikidata_suggestion_is_found_again_by_name_near_it(picks):
    client = FakeClient([
        _place("osm_W1", "Sagrada Familia", LatLng(41.80, 2.40)),     # same name, far away (Manresa's)
        _place("osm_N2", "Bar Sagrada", LatLng(41.4040, 2.1745)),    # nearby, another name
        _place("osm_W3", "Basílica de la Sagrada Família", LatLng(41.4037, 2.1745)),
    ])

    pick = _add(MAJORITY, "wd_Q48435", client=client)

    assert client.searches == ["Sagrada Família"]
    assert picks.loaded == ["osm_W3"]
    assert picks.marked == [("wd_Q48435", "osm_W3")]
    assert pick.added.place_id == "osm_W3"


def test_an_id_the_lookup_cant_find_falls_back_to_the_name(picks):
    picks.load_error = ("geo_x", MustVisitNotFound())
    client = FakeClient([_place("osm_N9", "Sagrada Família", SAGRADA)])

    pick = _add(MAJORITY, "geo_x", client=client)

    assert picks.loaded == ["geo_x", "osm_N9"]
    assert pick.added.place_id == "osm_N9"


def test_no_place_found_again_is_reported_and_nothing_added(picks):
    pick = _add(MAJORITY, "wd_Q48435", client=FakeClient([_place("osm_W1", "Park Güell", SAGRADA)]))

    assert picks.added == [] and picks.marked == []
    assert pick.added is None
    assert "couldn't find Sagrada Família" in pick.error


def test_a_place_off_the_trip_is_reported(picks):
    picks.load_error = (None, MustVisitOutsideTrip("Sagrada Família isn't on this trip: it's too far."))

    pick = _add(MAJORITY, "osm_W42")

    assert picks.added == [] and picks.marked == []
    assert pick.error == ("Sagrada Família has a majority, but couldn't be added to the must-visit places: "
                          "Sagrada Família isn't on this trip: it's too far.")


def test_a_place_on_the_list_already_is_marked_picked_without_an_error(picks):
    picks.add_error = MustVisitExists("Already added by friend.")

    pick = _add(MAJORITY, "osm_W42")

    assert picks.marked == [("osm_W42", "osm_W42")]
    assert pick.added is None and pick.error is None


def test_a_places_outage_is_reported_and_tried_again_on_the_next_vote(picks):
    picks.load_error = (None, PlacesUnavailable())

    pick = _add(MAJORITY, "osm_W42")

    assert picks.marked == []  # not remembered as picked, so the next vote tries again
    assert "tried again on the next vote" in pick.error


def test_a_vetoed_pick_is_not_added_again(picks):
    result = VoteResult("saved", voters=["uid-me", "friend"], member_count=3, picked_as="osm_W3", vetoed=True)
    assert _add(result, "wd_Q48435") is None
    assert picks.loaded == [] and picks.added == []


def test_nothing_happens_without_a_majority(picks):
    assert _add(VoteResult("saved", voters=["uid-me"], member_count=3), "osm_W42") is None
    assert picks.loaded == [] and picks.added == []


def test_nothing_happens_while_the_pick_is_still_on_the_list(picks):
    trip = _with_must_visits(_trip_with_members("uid-me", "friend", "third"), "osm_W3")
    result = VoteResult("saved", voters=["uid-me", "friend"], member_count=3, picked_as="osm_W3")

    assert _add(result, "wd_Q48435", trip=trip) is None
    assert picks.loaded == [] and picks.added == []


def test_a_pick_removed_from_the_list_is_added_again_by_the_next_majority_vote(picks):
    trip = _with_must_visits(_trip_with_members("uid-me", "friend", "third"), "osm_OTHER")  # osm_W3 was removed
    result = VoteResult("saved", voters=["uid-me", "friend"], member_count=3, picked_as="osm_W3")
    client = FakeClient([_place("osm_W3", "Sagrada Família", SAGRADA)])

    pick = _add(result, "wd_Q48435", client=client, trip=trip)

    assert pick.added.place_id == "osm_W3" and pick.error is None
    [doc] = picks.added
    assert (doc["addedBy"], doc["addedByVote"]) == ("uid-me", True)  # the member whose vote added it this time
    assert picks.marked == [("wd_Q48435", "osm_W3")]


def test_still_picked():
    trip = _with_must_visits(_trip_with_members("uid-me"), "osm_W3")
    assert group_picks.still_picked(trip, "osm_W3") is True
    assert group_picks.still_picked(trip, "osm_W4") is False
    assert group_picks.still_picked(trip, None) is False


# --- API, with the repository stubbed ---


@pytest.fixture
def client():
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile("uid-me")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[get_places_client] = lambda: MagicMock()
    yield TestClient(app)
    app.dependency_overrides.clear()


def _stub(monkeypatch, *, result: VoteResult | None = None, votes: dict | None = None, picked: dict | None = None,
          members=("uid-me", "friend"), must_visits=()) -> list:
    calls: list = []

    def fake_set(db, trip_id, uid, place_id, vote):
        calls.append((trip_id, uid, place_id, vote))
        return result or VoteResult("saved", voters=[uid], member_count=len(members) + 1)  # no majority by default

    monkeypatch.setattr(suggestion_votes, "set_vote", fake_set)
    monkeypatch.setattr(suggestion_votes, "read", lambda db, trip_id: suggestion_votes.VotesDoc(votes or {}, picked or {}))
    monkeypatch.setattr(trips_repo, "get_trip",
                        lambda db, trip_id: _with_must_visits(_trip_with_members(*members), *must_visits))
    return calls


def test_put_vote_returns_everyones_votes(client, monkeypatch):
    calls = _stub(monkeypatch, votes={"wd_Q1": {"uid-me": "up", "friend": "up"}}, picked={"wd_Q2": "osm_W2"},
                  must_visits=("osm_W2",))

    res = client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": "up"})

    assert res.status_code == 200
    assert res.json() == {"votes": {"wd_Q1": {"uid-me": "up", "friend": "up"}}, "picked": {"wd_Q2": "osm_W2"},
                          "vetoed": [], "mustVisitAdded": None, "mustVisitError": None, "mustVisitRemoved": None}
    assert calls == [("t1", "uid-me", "wd_Q1", "up")]


def test_put_vote_with_a_majority_adds_the_must_visit(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=["uid-me", "friend"], member_count=2))
    seen = []

    async def fake_add(db, trip, caller, result, place_id, name, near, client, config):
        seen.append((place_id, name, near))
        return group_picks.GroupPick(added=MustVisitPlace(place_id="osm_W3", name=name, added_by_vote=True))

    monkeypatch.setattr(group_picks, "add_if_majority", fake_add)

    res = client.put("/trips/t1/suggestion-votes", json={
        "placeId": "wd_Q1", "vote": "up", "name": "Sagrada Família", "latitude": 41.4, "longitude": 2.17})

    assert res.status_code == 200
    assert seen == [("wd_Q1", "Sagrada Família", LatLng(41.4, 2.17))]
    assert res.json()["mustVisitAdded"]["placeId"] == "osm_W3"
    assert res.json()["mustVisitAdded"]["addedByVote"] is True


def test_taking_a_vote_back_never_adds_a_must_visit(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=["friend"], member_count=1))
    monkeypatch.setattr(group_picks, "add_if_majority", lambda *a, **k: pytest.fail("must not add"))
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": None}).status_code == 200


def test_picks_no_longer_on_the_must_visit_list_are_not_reported(client, monkeypatch):
    _stub(monkeypatch, picked={"wd_Q1": "osm_W1", "wd_Q2": "osm_W2"}, must_visits=("osm_W2",))
    assert client.get("/trips/t1/suggestion-votes").json()["picked"] == {"wd_Q2": "osm_W2"}


def test_a_vote_for_a_removed_pick_tries_to_add_it_again(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=["uid-me", "friend"], member_count=2, picked_as="osm_W1"))
    seen = []

    async def fake_add(db, trip, caller, result, place_id, name, near, client, config):
        seen.append(place_id)
        return None

    monkeypatch.setattr(group_picks, "add_if_majority", fake_add)
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": "up"}).status_code == 200
    assert seen == ["wd_Q1"]  # add_if_majority decides whether it's still on the list


def test_vetoed_suggestions_are_reported(client, monkeypatch):
    _stub(monkeypatch, picked={"wd_Q1": "osm_W1", "wd_Q2": "osm_W2"}, must_visits=("osm_W2",))
    monkeypatch.setattr(suggestion_votes, "read", lambda db, trip_id: suggestion_votes.VotesDoc(
        {}, {"wd_Q1": "osm_W1", "wd_Q2": "osm_W2"}, {"osm_W1"}))
    body = client.get("/trips/t1/suggestion-votes").json()
    assert (body["vetoed"], body["picked"]) == (["wd_Q1"], {"wd_Q2": "osm_W2"})


def _group_pick_on_list(monkeypatch, place_id: str = "osm_W1") -> list:
    """The trip has the group pick `place_id` on its must-visit list; records remove_group_pick calls."""
    trip = _trip_with_members("uid-me", "friend")
    trip.must_visit = [MustVisitPlace(place_id=place_id, name="Sagrada Família", added_by="friend", added_by_vote=True)]
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: trip)
    removed: list = []

    def fake_remove(db, trip_id, pid, updated_by):
        removed.append((trip_id, pid, updated_by))
        trip.must_visit = []
        return trip

    monkeypatch.setattr(trips_repo, "remove_group_pick", fake_remove)
    return removed


def test_a_group_pick_that_drops_below_a_majority_comes_off_the_list(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=["friend"], member_count=2, picked_as="osm_W1"))
    removed = _group_pick_on_list(monkeypatch)

    res = client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": None})

    assert res.status_code == 200
    assert removed == [("t1", "osm_W1", "uid-me")]
    assert res.json()["mustVisitRemoved"] == "Sagrada Família"


def test_a_group_pick_that_keeps_its_majority_stays(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=["friend", "uid-me"], member_count=3, picked_as="osm_W1"))
    removed = _group_pick_on_list(monkeypatch)
    monkeypatch.setattr(group_picks, "add_if_majority", lambda *a, **k: _none())
    res = client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": None})
    assert removed == [] and res.json()["mustVisitRemoved"] is None


def test_a_hand_added_place_never_comes_off_when_votes_drop(client, monkeypatch):
    _stub(monkeypatch, result=VoteResult("saved", voters=[], member_count=2, picked_as="osm_W1"))
    removed = _group_pick_on_list(monkeypatch)
    trips_repo.get_trip(None, "t1").must_visit[0].added_by_vote = None  # added by hand, not by the group
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": None}).status_code == 200
    assert removed == []


async def _none():
    return None


def test_put_null_takes_the_vote_back(client, monkeypatch):
    calls = _stub(monkeypatch)
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": None}).status_code == 200
    assert calls == [("t1", "uid-me", "wd_Q1", None)]


def test_votes_of_people_who_left_are_not_counted(client, monkeypatch):
    _stub(monkeypatch, votes={"wd_Q1": {"friend": "up", "gone": "up"}, "wd_Q2": {"gone": "up"}})
    assert client.get("/trips/t1/suggestion-votes").json()["votes"] == {"wd_Q1": {"friend": "up"}}


@pytest.mark.parametrize("outcome,status", [("not_a_member", 403), ("trip_not_found", 404)])
def test_put_vote_errors(client, monkeypatch, outcome, status):
    _stub(monkeypatch, result=VoteResult(outcome))
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": "up"}).status_code == status


@pytest.mark.parametrize("body", [
    {"placeId": "wd_Q1", "vote": "maybe"},
    {"placeId": "wd_Q1", "vote": "down"},  # votes for only
    {"placeId": "", "vote": "up"},
    {"placeId": "x" * 301, "vote": "up"},
    {"placeId": "wd_Q1", "vote": "up", "latitude": 91},
    {"vote": "up"},
])
def test_put_vote_rejects_bad_bodies(client, monkeypatch, body):
    calls = _stub(monkeypatch)
    assert client.put("/trips/t1/suggestion-votes", json=body).status_code == 422
    assert calls == []


def test_get_votes_non_member_is_forbidden_even_on_public_trip(client, monkeypatch):
    _stub(monkeypatch, members=("friend",))
    monkeypatch.setattr(suggestion_votes, "read", lambda db, trip_id: pytest.fail("must not read"))
    assert client.get("/trips/t1/suggestion-votes").status_code == 403


def test_get_votes_missing_trip(client, monkeypatch):
    _stub(monkeypatch)
    monkeypatch.setattr(trips_repo, "get_trip", lambda db, trip_id: None)
    assert client.get("/trips/t1/suggestion-votes").status_code == 404


def test_votes_require_sign_in():
    client = TestClient(app)
    assert client.get("/trips/t1/suggestion-votes").status_code == 401
    assert client.put("/trips/t1/suggestion-votes", json={"placeId": "wd_Q1", "vote": "up"}).status_code == 401
