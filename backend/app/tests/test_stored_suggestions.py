"""Suggested for You, stored per traveler (app/services/suggestions.py): built once, read back, built again only when
what it's ranked from changes, it's a day old, or too many of its trips have gone."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

from app.schemas.trips import TripOut
from app.schemas.users import UserOut, UserPreferences
from app.services import browse, suggestions
from app.tests.test_browse_pages import _trip
from app.tests.test_trip_copies import FakeDb, Snap

NOW = datetime(2026, 5, 2, tzinfo=timezone.utc)


class Db(FakeDb):
    def get_all(self, refs, field_paths=None):  # type: ignore[no-untyped-def]
        return [Snap(ref) for ref in refs]


def _me(**prefs) -> UserOut:
    return UserOut(uid="me", username="me", email="me@example.com", auth_provider="password", created_at=NOW,
                   preferences=UserPreferences(**prefs))


@pytest.fixture
def world(monkeypatch):
    db = Db()
    listings: list[int] = []
    own: list[TripOut] = []

    def listed(_db, when, limit):
        listings.append(limit)
        trips = [TripOut.model_validate(d) for p, d in db.store.items() if p.count("/") == 1
                 and d.get("isPublic") and d.get("isSharedOnHomepage")]
        return sorted(trips, key=lambda t: t.updated_at, reverse=True)[:limit]

    monkeypatch.setattr(browse.trips_repo, "list_browse_trips_after", listed)
    monkeypatch.setattr(suggestions.trips_repo, "list_user_trips", lambda _db, _uid: own)
    browse.clear_listing()
    yield db, listings, own
    browse.clear_listing()


def _list(db: Db, *trips: TripOut) -> None:
    for t in trips:
        db.store[f"trips/{t.id}"] = t.model_dump(by_alias=True)


def _inline(monkeypatch, user: UserOut | None = None) -> None:
    """Background work runs at once (to see what it stores), with the traveler it looks up."""
    from app.services import background

    monkeypatch.setattr(background, "MODE", "inline")
    monkeypatch.setattr("app.repositories.users.get_user", lambda _db, _uid: user)


def test_builds_ten_once_then_reads_them_back_in_one_read(world):
    db, listings, _ = world
    _list(db, *[_trip(i, styles=["food"]) for i in range(15)])
    first = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert len(first.items) == 10 and first.why is None
    stored = db.store["forYou/me"]
    assert (stored["uid"], stored["username"], stored["stale"]) == ("me", "me", False)
    assert [i["trip"]["id"] for i in stored["items"]] == [t.id for t, _ in first.items]
    assert stored["items"][0]["trip"]["name"] == first.items[0][0].name  # the card itself, not just its id
    assert listings == [browse.SUGGEST_SCAN]

    browse.clear_listing()  # a later visit, the shared listing gone too
    db.get_all = None  # and no trip is read: the cards are stored
    again = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW + timedelta(hours=3))
    assert [t.id for t, _ in again.items] == [i["trip"]["id"] for i in stored["items"]]
    # Read back, nothing ranked: the shared listing (kept for everyone a few minutes) is read only for the cards'
    # current prices and ratings, and the trips themselves never.
    assert listings == [browse.SUGGEST_SCAN, browse.SUGGEST_SCAN]
    assert again.items[0][1] == "Because you like food"
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW + timedelta(hours=3))
    assert len(listings) == 2  # the listing kept: nothing read again


def test_marked_stale_it_is_built_again_in_the_background(world, monkeypatch):
    db, _, _ = world
    _list(db, *[_trip(i, styles=["food"] if i < 5 else ["museums"]) for i in range(12)])
    matched = lambda page: [t.id for t, r in page.items if r.startswith("Because you")]
    first = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert set(matched(first)) == {f"t{i}" for i in range(5)}
    _inline(monkeypatch, _me(styles=["museums"]))
    suggestions.mark_stale(db, ["me"])  # they changed their profile's styles: rebuilt then, not on their next visit
    assert db.store["forYou/me"]["stale"] is False
    rebuilt = suggestions.suggestions_for(db, _me(styles=["museums"]), now=NOW)
    assert set(matched(rebuilt)) == {f"t{i}" for i in range(5, 12)}


def test_a_stale_list_shows_as_stored_while_the_new_one_is_built(world, monkeypatch):
    db, listings, _ = world
    _list(db, *[_trip(i, styles=["food"] if i < 5 else ["museums"]) for i in range(12)])
    first = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    db.store["forYou/me"]["stale"] = True  # marked while background work was off
    _inline(monkeypatch)
    shown = suggestions.suggestions_for(db, _me(styles=["museums"]), now=NOW)
    assert [t.id for t, _ in shown.items] == [t.id for t, _ in first.items]  # nobody waited for the new list
    assert db.store["forYou/me"]["stale"] is False  # it's ready for the next visit
    assert "t5" in [i["trip"]["id"] for i in db.store["forYou/me"]["items"][:7]]


def test_a_day_old_list_is_built_again_in_the_background(world, monkeypatch):
    db, listings, _ = world
    _list(db, *[_trip(i) for i in range(10)])
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    browse.clear_listing()
    _inline(monkeypatch)
    later = NOW + suggestions.MAX_AGE + timedelta(minutes=1)
    assert len(suggestions.suggestions_for(db, _me(styles=["food"]), now=later).items) == 10
    assert len(listings) == 2 and db.store["forYou/me"]["builtAt"] == later


def test_trips_unlisted_since_drop_out_and_too_few_left_rebuilds(world):
    db, listings, _ = world
    _list(db, *[_trip(i) for i in range(10)])
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    db.store["trips/t0"]["isSharedOnHomepage"] = False
    browse.clear_listing()
    browse.listing(db)  # this process reads the listing again (for anyone's page)
    one_gone = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert "t0" not in [t.id for t, _ in one_gone.items] and len(one_gone.items) == 9
    assert len(listings) == 2  # nine left: still the stored list, nothing ranked

    for i in range(1, 6):
        del db.store[f"trips/t{i}"]
    browse.clear_listing()
    browse.listing(db)
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert len(db.store["forYou/me"]["items"]) == 4  # four left: built again, from what's listed now


def test_with_nothing_of_their_own_it_stores_curated_stand_ins_and_why(world):
    db, _, _ = world
    _list(db, *[_trip(i, owner="Waypoint_Originals") for i in range(8)])
    page = suggestions.suggestions_for(db, _me(), now=NOW)
    assert page.why == "no_taste" and len(page.items) == browse.STARTER_COUNT
    assert db.store["forYou/me"]["why"] == "no_taste"
    assert suggestions.suggestions_for(db, _me(), now=NOW).why == "no_taste"  # read back


def test_signed_out_everyone_gets_the_same_curated_few_from_the_shared_listing(world):
    db, listings, _ = world
    _list(db, *[_trip(i, owner="Waypoint_Originals") for i in range(3)])
    for _ in range(3):
        page = suggestions.suggestions_for(db, None, now=NOW)
        assert page.why == "signed_out" and len(page.items) == 3
    assert listings == [browse.SUGGEST_SCAN]  # one listing read for all three
    assert not any(p.startswith("forYou/") for p in db.store)


def test_the_search_narrows_the_stored_list(world):
    db, _, _ = world
    _list(db, _trip(1, where="Paris, France"), _trip(2, where="Lisbon, Portugal"))
    page = suggestions.suggestions_for(db, _me(styles=["food"]), q="paris", now=NOW)
    assert [t.id for t, _ in page.items] == ["t1"]


# --- What marks a traveler's list stale ---

@pytest.fixture
def marked(monkeypatch):
    calls: list[set[str]] = []
    monkeypatch.setattr(suggestions, "mark_stale", lambda _db, uids: calls.append(set(uids)))
    return calls


def test_changing_profile_preferences_marks_it(monkeypatch, marked):
    from unittest.mock import MagicMock

    from app.schemas.users import UserUpdate
    from app.services import users as users_service

    monkeypatch.setattr(users_service.users_repo, "update_user", lambda *a, **k: MagicMock())
    caller = MagicMock(uid="me")
    users_service.update_profile(MagicMock(), caller, UserUpdate(preferences=UserPreferences(styles=["food"])))
    assert marked == [{"me"}]
    users_service.update_profile(MagicMock(), caller, UserUpdate(username="new_name"))
    assert marked == [{"me"}, {"me"}]  # stored with their username: built again with the new one


def test_deleting_a_trip_marks_everyone_who_was_on_it(monkeypatch, marked):
    from unittest.mock import MagicMock

    from app.services import trips as trips_service

    monkeypatch.setattr(trips_service.trips_repo, "delete_trip", lambda _db, _id: None)
    trips_service.delete_trip(MagicMock(), "t1", members=["owner", "friend"])
    assert marked == [{"owner", "friend"}]


def test_joining_a_trip_marks_the_one_who_joined(monkeypatch, marked):
    from unittest.mock import MagicMock

    from app.services import members

    monkeypatch.setattr(members.invites_repo, "accept_invite", lambda *a: "accepted")
    monkeypatch.setattr(members.invites_repo, "get_invite", lambda *a: MagicMock())
    members.accept_invite(MagicMock(), MagicMock(uid="me"), "inv1")
    assert marked == [{"me"}]


def test_mark_stale_flags_the_stored_list(world):
    db, _, _ = world
    suggestions.mark_stale(db, ["me", "guest", ""])
    assert db.store == {"forYou/me": {"stale": True}}


@pytest.mark.parametrize(("styles", "trip_type", "pace", "reason"), [
    (["food"], None, None, "Because you like food"),
    (["food", "museums"], None, None, "Because you like food and museums"),
    (["roadside"], "road_trip", None, "Because you like roadside stops and often plan road trips"),
    (["nature"], "destination", "relaxed",
     "Because you like nature, often plan trips to one destination and travel at a relaxed pace"),
])
def test_reasons_read_as_a_sentence_about_the_traveler(styles, trip_type, pace, reason):
    assert browse.reason_for(styles, trip_type, pace) == reason


def test_a_list_stored_in_an_older_format_is_built_again(world):
    db, listings, _ = world
    _list(db, *[_trip(i) for i in range(10)])
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    db.store["forYou/me"]["format"] = 4  # say, reasons worded the old way
    db.store["forYou/me"]["items"][0]["reason"] = "Matches your interest in food"
    browse.clear_listing()
    page = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert len(listings) == 2
    assert {r for _, r in page.items} == {"Because you like food"}


def test_a_short_list_is_topped_up_with_the_teams_and_the_newest_community_trips(world):
    db, _, _ = world
    _list(db, _trip(0, styles=["food"]), _trip(1, owner="Waypoint_Originals", styles=["museums"]),
          *[_trip(i, owner="ana", styles=["beaches"]) for i in range(2, 14)])
    page = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert len(page.items) == suggestions.SUGGESTED_COUNT and page.why is None
    assert page.items[0] == (page.items[0][0], "Because you like food")  # the match first
    assert (page.items[1][0].id, page.items[1][1]) == ("t1", browse.STARTER_REASON)  # then the team's
    assert {r for _, r in page.items[2:]} == {"Recently shared by @ana"}  # then the newest community trips


def test_with_no_picks_community_trips_fill_in_after_the_teams(world):
    db, _, _ = world
    _list(db, _trip(0, owner="Waypoint_Originals"), *[_trip(i, owner="ana") for i in range(1, 9)])
    page = suggestions.suggestions_for(db, None, now=NOW)
    assert page.items[0][0].id == "t0" and len(page.items) == browse.STARTER_COUNT
    assert page.items[1][1] == "Recently shared by @ana"


def test_a_stored_list_shows_each_trips_card_as_it_is_now_with_its_price(world):
    db, _, _ = world
    _list(db, *[_trip(i, styles=["food"]) for i in range(10)])
    suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)  # stored before trips had prices
    assert db.store["forYou/me"]["items"][0]["trip"].get("costUsd") is None
    browse.clear_listing()
    priced = [t.model_copy(update={"name": "Renamed"}) for t in [_trip(i, styles=["food"]) for i in range(10)]]
    from app.services.trips import browse_out
    cards = [browse_out(t).model_copy(update={"cost_usd": 1000.0 + i}) for i, t in enumerate(priced)]
    browse._listing = (__import__("time").monotonic(), [browse.Listed(c, None) for c in cards])
    page = suggestions.suggestions_for(db, _me(styles=["food"]), now=NOW)
    assert {t.cost_usd for t, _ in page.items} == {1000.0 + i for i in range(10)}
    assert {t.name for t, _ in page.items} == {"Renamed"}
    assert all(r == "Because you like food" for _, r in page.items)  # the reasons stay as stored


def test_hotel_or_airline_changes_to_the_profile_dont_rebuild_it(monkeypatch, marked):
    from unittest.mock import MagicMock

    from app.schemas.users import UserUpdate
    from app.services import users as users_service

    monkeypatch.setattr(users_service.users_repo, "update_user", lambda *a, **k: MagicMock())
    me = _me(styles=["food"], pacing="relaxed").model_copy(update={"username": "me_name"})
    monkeypatch.setattr(users_service.users_repo, "get_user", lambda _db, _uid: me)  # the profile as it was
    caller = MagicMock(uid="me")
    users_service.update_profile(MagicMock(), caller, UserUpdate(preferences=UserPreferences(
        styles=["food"], pacing="relaxed", preferred_airlines=["TAP"], accommodations=["hostel"],
        excluded_airlines=["Spirit"], suggest_hotels=False)))
    assert marked == []  # nothing it's ranked from changed
    users_service.update_profile(MagicMock(), caller, UserUpdate(username="me_name"))
    assert marked == []  # the same username
    users_service.update_profile(MagicMock(), caller, UserUpdate(preferences=UserPreferences(styles=["museums"])))
    assert marked == [{"me"}]
