"""Acceptance tests for three user stories, one test per acceptance criterion, through the API:

  Story 1  Suggested and premade trips: browsing them, Suggested for You, previewing one and copying it
  Story 2  The trip's shared photo album and journal
  Story 3  The end of the trip: ending it with a review, the slideshow, the map, Trip Wrapped and downloads

Each test quotes its criterion. These cover what the API does for each one; what the pages show is covered by the
frontend's tests for the same criteria. `scripts/test-sprint3.sh` runs both, story by story.
"""

from __future__ import annotations

import io
import json
import zipfile
from datetime import datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_db
from app.rate_limit import limit_places_optional
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut, UserPreferences
from app.services import background, browse, browse_index, trip_journal
from app.tests import test_browse_index as index_fakes
from app.tests import test_trip_copies as copy_fakes
from app.tests.test_browse_pages import T0, _trip as _listed_trip, listed  # noqa: F401  (fixture)
from app.tests.test_trip_album import FakeDb, _client, _image, _trip
from app.tests.test_trip_checkoffs import _check, planned  # noqa: F401  (fixture)
from app.tests.test_trip_travel import _clear_overrides, _finish, db  # noqa: F401  (fixtures)

pytestmark = pytest.mark.user_stories


def _traveler(uid: str = "me", **prefs: Any) -> UserOut:
    return UserOut(uid=uid, username=uid, email=f"{uid}@example.com", auth_provider="password", created_at=T0,
                   preferences=UserPreferences(**prefs))


def _browse_client(db_: Any, caller: UserOut) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db_
    app.dependency_overrides[limit_places_optional] = lambda: caller
    return TestClient(app)


@pytest.fixture(autouse=True)
def _no_overrides_left():
    yield
    app.dependency_overrides.clear()


# =====================================================================================================================
# Story 1: As a user, I would like to view suggested and pregenerated trips, and get recommended new trips to view
# based on my preferences.
# =====================================================================================================================

class TestStory1SuggestedTrips:
    def test_ac1_the_home_page_lists_curated_premade_trips(self, listed):  # noqa: F811
        """Given a user has an account, when the user opens the home page, then the user should see a list of
        curated suggested premade trips."""
        trips, _ = listed
        trips += [_listed_trip(0, owner=browse.CURATED_USERNAME, where="Kyoto, Japan"),
                  _listed_trip(1, owner=browse.CURATED_USERNAME, where="Lisbon, Portugal"),
                  _listed_trip(2, owner="maria", where="Austin, TX")]
        client = _browse_client(MagicMock(), _traveler())
        shelf = client.get("/trips/browse", params={"limit": 12})  # the home page's row of trips
        assert shelf.status_code == 200, shelf.text
        assert {t["id"] for t in shelf.json()} >= {"t0", "t1"}
        curated = client.get("/trips/browse/page", params={"section": "curated"}).json()["items"]
        assert [t["id"] for t in curated] == ["t0", "t1"]

    def test_ac2_browse_trips_suggests_trips_from_their_preferences_and_past_trips(self, listed, monkeypatch):  # noqa: F811
        """Given a user has previous trips and/or trip preferences set, when the user opens "Browse Trips", then the
        user should see a "suggested for you" style feed with premade trips based on their preferences and/or
        previous trips."""
        trips, _ = listed
        trips += [_listed_trip(0, styles=["food"], where="Bologna, Italy"),
                  _listed_trip(1, styles=["museums", "history"], where="Paris, France"),
                  _listed_trip(2, styles=["nightlife"], where="Ibiza, Spain")]
        # They like museums (their profile) and have planned a history trip; they never want nightlife trips.
        own = TripOut.model_validate({
            "id": "mine1", "name": "Rome", "tripType": "destination", "startDate": "2026-03-01", "endDate": "2026-03-05",
            "isRoundTrip": False, "visibility": "private", "destinationSummary": "Rome, Italy",
            "preferences": {"styles": ["history"], "tripStyles": ["history"]},
            "tripMembers": {"me": {"userId": "me", "username": "me", "role": "owner", "joinedAt": T0}},
            "createdAt": T0, "updatedAt": T0})
        monkeypatch.setattr(browse.trips_repo, "list_user_trips", lambda _db, _uid: [own])
        caller = _traveler(styles=["museums"], excluded_styles=["nightlife"])
        res = _browse_client(FakeDb(), caller).get("/trips/browse/suggested")
        assert res.status_code == 200, res.text
        body = res.json()
        ids = [i["trip"]["id"] for i in body["items"]]
        assert ids[0] == "t1"  # museums and history: their taste
        assert "t2" not in ids  # nightlife, which they excluded, is never suggested
        assert body["items"][0]["reason"]  # each says why it's there

    def test_ac3_browse_trips_lists_curated_and_community_trips_with_filters(self, listed):  # noqa: F811
        """Given a user has an account, when the user opens the "Browse Trips" page, then the user should see a full
        list of premade curated trips and community trips, with options to filter for locations/regions, trip
        styles, and budgets."""
        trips, _ = listed
        trips += [_listed_trip(0, owner=browse.CURATED_USERNAME, where="Kyoto, Japan", styles=["museums"], budget=3000),
                  _listed_trip(1, where="Paris, France", styles=["museums"], budget=2000),
                  _listed_trip(2, where="Austin, TX", styles=["food"], budget=400)]
        client = _browse_client(MagicMock(), _traveler())
        page = lambda **params: [t["id"] for t in client.get("/trips/browse/page", params=params).json()["items"]]
        assert page(section="all", sort="newest") == ["t0", "t1", "t2"]
        assert page(section="curated") == ["t0"]
        assert page(section="community", sort="newest") == ["t1", "t2"]
        assert page(region="asia") == ["t0"]
        assert page(region="north-america") == ["t2"]
        assert sorted(page(styles="museums")) == ["t0", "t1"]
        assert page(budget="budget") == ["t2"]

    def test_ac4_opening_a_premade_trip_shows_its_preview(self, monkeypatch):
        """Given a user has an account, when the user clicks on a premade trip, then the user should be sent to a trip
        preview page with a simple view of the premade trip."""
        monkeypatch.setattr(background, "MODE", "inline")

        async def plan_and_route(_db, trip):  # type: ignore[no-untyped-def]
            return index_fakes._plan(trip.id), None

        monkeypatch.setattr(browse_index, "_plan_and_route", plan_and_route)
        fake = index_fakes.FakeDb()
        index_fakes._put(fake, _listed_trip(1, owner=browse.CURATED_USERNAME))
        browse_index.refresh(fake, "t1")
        res = index_fakes._get_preview(fake, "me")
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["trip"]["name"] == "Trip 1" and body["mine"] is False
        assert body["plan"]["days"][0]["activities"][0]["name"] == "Belém Tower"  # its layout, day by day
        assert body["plan"]["budget"]["totalUsd"] == 1074  # and what it costs

    def test_ac5_adding_the_trip_copies_it_into_their_own_editable_trip(self, monkeypatch):
        """Given a user has a trip preview open, when the user clicks on a button to add this trip, then the trip
        should be cloned and the user is sent to the trip planning page to edit."""
        fake = copy_fakes.FakeDb()
        copy_fakes._source(fake)
        monkeypatch.setattr("app.repositories.trips.get_trip",
                            lambda _db, trip_id: TripOut.model_validate(fake.store[f"trips/{trip_id}"]))
        res = copy_fakes._call(fake, {"startDate": "2026-09-10", "endDate": "2026-09-14", "suggestHotels": False,
                                      "suggestTransport": False})
        assert res.status_code == 201, res.json()
        copy = res.json()["trip"]
        assert res.json()["planCopied"] is True  # the plan comes with it, ready to edit
        assert copy["id"] != "src" and list(copy["tripMembers"]) == ["copier"]
        assert copy["tripMembers"]["copier"]["role"] == "owner" and copy["visibility"] == "private"
        assert f"trips/{copy['id']}/days/2026-09-10" in fake.store  # its days, on the new dates


# =====================================================================================================================
# Story 2: As a user, I want to add photos to a shared trip photo album for an entire group to view alongside journal
# entries.
# =====================================================================================================================

def _upload(uid: str, db_: FakeDb, *, day: int | None, place: str | None, **extra: Any):  # type: ignore[no-untyped-def]
    data: dict[str, str] = {k: v for k, v in extra.items()}
    if day is not None:
        data["day"] = str(day)
    if place is not None:
        data["location"] = json.dumps({"name": place, "lat": 38.69, "lng": -9.21})
    return _client(db_, uid).post("/trips/t1/album", files={"photo": ("x.jpg", _image(), "image/jpeg")}, data=data)


class TestStory2PhotoAlbumAndJournal:
    def test_ac1_a_photo_is_added_with_the_day_and_location_chosen(self):
        """Given a user has a trip, when a user adds a photo to the trip, then they can choose which location and day
        before uploading the photo."""
        db_ = FakeDb()
        _trip(db_)
        res = _upload("friend", db_, day=2, place="Belém Tower", caption="Sunset")
        assert res.status_code == 201, res.text
        photo = res.json()
        assert (photo["day"], photo["location"]["name"], photo["caption"]) == (2, "Belém Tower", "Sunset")

    def test_ac2_the_album_has_each_photo_with_the_day_and_place_to_filter_by(self):
        """Given a user added a photo to a trip, when a user opens the photo album, then their photo should appear and
        can be filtered by location and/or day."""
        db_ = FakeDb()
        _trip(db_)
        _upload("friend", db_, day=1, place="Alfama")
        _upload("friend", db_, day=2, place="Belém Tower")
        _upload("friend", db_, day=None, place=None)
        photos = _client(db_, "friend").get("/trips/t1/album").json()["photos"]
        assert [(p["day"], (p["location"] or {}).get("name")) for p in photos] == [
            (1, "Alfama"), (2, "Belém Tower"), (None, None)]  # by day: what the day and place filters go by

    def test_ac3_everyone_on_a_group_trip_sees_a_members_photo(self):
        """Given a user is in a group trip, when a user uploads a photo to the trip photo album, then other people in
        the group can view the photo as well."""
        db_ = FakeDb()
        _trip(db_)
        added = _upload("friend", db_, day=1, place="Alfama").json()
        owner = _client(db_, "owner")
        assert [p["id"] for p in owner.get("/trips/t1/album").json()["photos"]] == [added["id"]]
        image = owner.get(f"/trips/t1/album/{added['id']}/image")
        assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
        assert _client(db_, "stranger").get("/trips/t1/album").status_code == 403  # only the group

    def test_ac4_a_journal_entry_is_stored_with_its_day_and_location(self):
        """Given a user has an account, when the user clicks "add journal entry", then the user can specify day,
        location, and give a journal entry and store it."""
        db_ = FakeDb()
        _trip(db_)
        res = _client(db_, "friend").post("/trips/t1/journal", json={
            "text": "Pastéis at Belém", "day": 2, "location": {"name": "Belém Tower", "lat": 38.69, "lng": -9.21}})
        assert res.status_code == 201, res.text
        [entry] = _client(db_, "owner").get("/trips/t1/journal").json()["entries"]
        assert (entry["text"], entry["day"], entry["location"]["name"]) == ("Pastéis at Belém", 2, "Belém Tower")

    def test_ac5_an_entry_goes_with_the_photos_of_its_day_and_activity(self):
        """Given a user has an account, when a user adds a journal entry, then their journal entry can be viewed
        alongside the associated day/activity and associated photos (if available)."""
        db_ = FakeDb()
        _trip(db_)
        _upload("owner", db_, day=2, place="Belém Tower")
        _upload("owner", db_, day=1, place="Alfama")
        _client(db_, "friend").post("/trips/t1/journal", json={"text": "The tower", "day": 2,
                                                              "location": {"name": "Belém Tower"}})
        client = _client(db_, "friend")
        [entry] = client.get("/trips/t1/journal").json()["entries"]
        photos = client.get("/trips/t1/album").json()["photos"]
        alongside = [p for p in photos if p["day"] == entry["day"] and p["location"]["name"] == entry["location"]["name"]]
        assert len(alongside) == 1  # the photo of that day and place, which the page shows with it


# =====================================================================================================================
# Story 3: As a user, I want to view an end-of-trip overview page with an overview slideshow and an end-of-trip
# review/ratings.
# =====================================================================================================================

def _ended(db_: FakeDb) -> None:
    db_.store["trips/t1"].update({"endedAt": datetime(2026, 6, 6, tzinfo=timezone.utc), "endedBy": "owner"})


class TestStory3EndOfTrip:
    def test_ac1_ending_the_trip_with_a_rating_final_entry_place_ratings_and_a_favorite(self, planned):  # noqa: F811
        """Given a user has a trip, when the user completes the trip (adds photos, journals, etc), then the user has
        the option to end the trip and score/rate their trip, give a final end of trip journal entry, and
        rate/highlight favorite activities."""
        # Ending it asks for the trip's rating first.
        version = planned.store["trips/t1"]["version"]
        refused = _client(planned, "owner").post(f"/trips/t1/end?expectedVersion={version}")
        assert refused.status_code == 409 and refused.json()["error"]["code"] == "TRIP_REVIEW_NEEDED"

        # Each member rates the places (a favorite of their own each), and the owner writes a final entry.
        assert _client(planned, "friend").put("/trips/t1/reviews/p1", json={"stars": 5}).status_code == 200
        assert _client(planned, "owner").put("/trips/t1/reviews/p1", json={"stars": 4}).status_code == 200
        _client(planned, "owner").put("/trips/t1/reviews/p2", json={"stars": 2, "text": "Too crowded"})
        assert _client(planned, "friend").put("/trips/t1/trip-review", json={"stars": 4, "favoriteKey": "p1"}).status_code == 200
        rated = _client(planned, "owner").put("/trips/t1/trip-review", json={"stars": 5, "favoriteKey": "p1"})
        assert rated.status_code == 200, rated.text
        final = _client(planned, "owner").put("/trips/t1/journal/final", json={"text": "Best week of the year."})
        assert final.status_code == 200 and final.json()["isFinal"] is True

        # The owner ends it, for everyone.
        version = planned.store["trips/t1"]["version"]
        ended = _client(planned, "owner").post(f"/trips/t1/end?expectedVersion={version}")
        assert ended.status_code == 200, ended.text
        assert _client(planned, "friend").get("/trips/t1").json()["status"] == "completed"

        ratings = _client(planned, "friend").get("/trips/t1/trip-review").json()
        assert (ratings["average"], ratings["count"]) == (4.5, 2)
        assert ratings["favorites"]["p1"]["count"] == 2  # the activity they both highlighted
        places = _client(planned, "friend").get("/trips/t1/reviews").json()["places"]
        assert places == {"p1": {"average": 4.5, "count": 2}, "p2": {"average": 2.0, "count": 1}}
        entries = _client(planned, "friend").get("/trips/t1/journal").json()["entries"]
        assert entries[-1]["text"] == "Best week of the year." and entries[-1]["isFinal"]

        # And from then on it's final: no more ratings or entries, for anyone.
        assert _client(planned, "friend").put("/trips/t1/trip-review", json={"stars": 1}).status_code == 409
        assert _client(planned, "friend").put("/trips/t1/reviews/p1", json={"stars": 1}).status_code == 409

    def test_ac2_the_slideshow_has_every_photo_with_its_day_place_and_time(self):
        """Given a user has completed a trip, when the user views the end of trip overview, then the overview should
        show a cinematic slideshow of the photos taken during the trip at each location."""
        db_ = FakeDb()
        _trip(db_)
        _upload("owner", db_, day=1, place="Alfama", takenAt="2026-06-01T17:00:00")
        _upload("friend", db_, day=1, place="Belém Tower", takenAt="2026-06-01T09:00:00")
        _ended(db_)
        client = _client(db_, "friend")
        photos = client.get("/trips/t1/album").json()["photos"]
        # What the slideshow orders by (day, place and when taken), and who took each (just mine, or everyone's).
        assert [(p["day"], p["location"]["name"], p["takenAt"][:16], p["uploadedBy"]) for p in photos] == [
            (1, "Belém Tower", "2026-06-01T09:00", "friend"), (1, "Alfama", "2026-06-01T17:00", "owner")]
        full = client.get(f"/trips/t1/album/{photos[0]['id']}/image?size=full")
        assert full.status_code == 200 and full.content[:3] == b"\xff\xd8\xff"  # at full size, after the trip too

    def test_ac3_the_overview_map_has_every_place_with_its_photos(self):
        """Given a user has completed a trip, when the user is on the overview page, then the user can browse a map
        with all visited locations and photos associated."""
        db_ = FakeDb()
        _trip(db_)
        _upload("friend", db_, day=2, place="Belém Tower")
        _ended(db_)
        [photo] = _client(db_, "owner").get("/trips/t1/album").json()["photos"]
        assert (photo["location"]["lat"], photo["location"]["lng"]) == (38.69, -9.21)  # where it goes on the map

    def test_ac4_trip_wrapped_is_kept_once_the_trip_has_ended_with_what_was_spent(self, db):  # noqa: F811
        """Given a user has completed a trip, when the user is on the overview page, then the user can export/share
        their end of trip overview in a "spotify wrapped style" with distances, locations, budget/spending, etc."""
        db.store["trips/t1"]["finishedAt"] = T0
        spent = _client(db, "owner").post("/trips/t1/expenses", json={
            "title": "Dinner", "category": "food", "amountCents": 8_000, "paidBy": "owner", "splitMode": "equal",
            "participants": ["owner", "friend"]})
        assert spent.status_code == 201, spent.text
        _ended(db)
        budget = _client(db, "friend").get("/trips/t1/budget").json()
        assert (budget["spentCents"], budget["myShareCents"]) == (8_000, 4_000)  # the Wrapped's real cost
        client = _client(db, "friend")
        made = client.put("/trips/t1/wrapped", json={"snapshot": {"spending": {"groupCents": 8_000}}})
        assert made.status_code == 200, made.text
        again = client.put("/trips/t1/wrapped", json={"snapshot": {"spending": {"groupCents": 1}}})
        assert again.json()["snapshot"] == {"spending": {"groupCents": 8_000}}  # made once: the same every time
        client.headers["Authorization"] = "Bearer signed-in"  # as the app sends it: the ended-trip check runs on it
        late = client.post("/trips/t1/expenses", json={"title": "Late", "category": "food", "amountCents": 100,
                                                       "paidBy": "friend", "splitMode": "equal",
                                                       "participants": ["owner", "friend"]})
        assert late.status_code == 409 and late.json()["error"]["code"] == "TRIP_ENDED"  # spending is final

    def test_ac5_the_photo_library_and_journal_download(self):
        """Given a user has completed a trip, when the user is on the overview page, then the user can export/download
        the full photo library and journal entries."""
        db_ = FakeDb()
        trip = _trip(db_)
        _upload("owner", db_, day=1, place="Alfama")
        _upload("friend", db_, day=2, place="Belém Tower")
        trip_journal.add_entry(db_, trip, _user_out("friend"), "The tower at dawn", 2, None)
        trip_journal.save_final_entry(db_, trip, _user_out("friend"), "So long, Lisbon")
        _ended(db_)
        client = _client(db_, "friend")
        photos = zipfile.ZipFile(io.BytesIO(client.get("/trips/t1/album/download").content))
        assert photos.namelist() == ["Day 01 - Alfama.jpg", "Day 02 - Belem Tower.jpg", "captions.txt"]
        journal = zipfile.ZipFile(io.BytesIO(client.get("/trips/t1/journal/download").content))
        assert journal.namelist() == ["Day 02 - by friend_name.docx", "Final thoughts - by friend_name.docx"]


def _user_out(uid: str) -> UserOut:
    from app.tests.test_trip_album import _user

    return _user(uid)

