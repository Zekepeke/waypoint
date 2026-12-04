"""A listed trip's published copy (app/services/trip_publishing.py): once its planning is finished, Browse Trips lists
a separate copy of the plan as it was, so living the trip (and ending it) doesn't change what's listed."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any

import pytest

from app.repositories import trips as trips_repo
from app.schemas.trips import TripOut
from app.services import browse_index, trip_publishing, trips as trips_service
from app.tests import test_trip_copies as fakes

NOW = datetime(2026, 5, 20, tzinfo=timezone.utc)


class FakeDb(fakes.FakeDb):
    def recursive_delete(self, ref: Any) -> None:
        for path in [p for p in self.store if p == ref.path or p.startswith(ref.path + "/")]:
            del self.store[path]


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    """A listed community trip (the copy tests' Lisbon trip) whose planning is finished, rated twice in Browse."""
    db = FakeDb()
    fakes._source(db)
    db.store["trips/src"].update({"finishedAt": NOW, "currentDay": 1, "completedDays": {},
                                  "ratingSum": 9.0, "ratingCount": 2})
    db.store["trips/src/ratings/r1"] = {"stars": 4.5, "updatedAt": NOW}
    db.store["trips/src/ratings/r2"] = {"stars": 4.5, "updatedAt": NOW}
    db.store["users/owner"] = {"username": "maria", "email": "maria@example.com", "authProvider": "password",
                               "createdAt": NOW}
    changed: list[str] = []
    monkeypatch.setattr(trips_repo, "_index_changed", lambda _db, trip_id: changed.append(trip_id))
    db.index_changed = changed  # type: ignore[attr-defined]
    return db


def _trip(db: FakeDb, trip_id: str) -> TripOut:
    return TripOut.model_validate({**db.store[f"trips/{trip_id}"], "id": trip_id})


def test_finishing_a_listed_trips_planning_lists_a_separate_copy_of_it(db):
    copy_id = trip_publishing.publish(db, "src")
    assert copy_id is not None
    copy, original = _trip(db, copy_id), _trip(db, "src")
    assert (copy.name, copy.description, copy.published_from) == ("Five days in Lisbon", "Tiles and tarts.", "src")
    assert copy.is_public and copy.is_shared_on_homepage and copy.visibility == "public"
    assert list(copy.trip_members) == ["owner"]  # still the owner's, on its card
    assert copy.finished_at is None and copy.copied_from is None  # the plan, not the trip being lived
    assert (copy.rating_sum, copy.rating_count) == (9.0, 2)  # Browse ratings follow the listing
    assert {p.rsplit("/", 1)[1] for p in db.store if p.startswith(f"trips/{copy_id}/ratings/")} == {"r1", "r2"}
    assert f"trips/{copy_id}/days/2026-06-01" in db.store  # the whole plan, on the same dates
    # Browse lists the copy in place of the trip; the owner's choices on the trip stay as they set them.
    assert original.published_as == copy_id and original.is_shared_on_homepage
    assert browse_index.is_listed(copy) and not browse_index.is_listed(original)
    assert set(db.index_changed) == {"src", copy_id}


def test_living_the_trip_after_doesnt_change_whats_listed(db):
    copy_id = trip_publishing.publish(db, "src")
    db.store["trips/src/days/2026-06-02"]["activities"] = [{"name": "Somewhere else entirely"}]
    db.store["trips/src"].update({"endedAt": NOW, "name": "Our Lisbon week"})
    copy = _trip(db, copy_id)
    assert copy.name == "Five days in Lisbon" and copy.ended_at is None
    assert db.store[f"trips/{copy_id}/days/2026-06-02"]["activities"] == [{"name": "Visit 1"}]


@pytest.mark.parametrize("change", [
    {"finishedAt": None},  # still being planned: listed as it is, as the owner works on it
    {"isSharedOnHomepage": False},  # not listed: nothing to publish
])
def test_nothing_is_published_for_a_trip_being_planned_or_not_listed(db, change):
    db.store["trips/src"].update(change)
    assert trip_publishing.publish(db, "src") is None
    assert not any(t.get("publishedFrom") for t in db.store.values())


def test_the_copy_follows_the_owners_listing_choice(db):
    copy_id = trip_publishing.publish(db, "src")
    db.store["trips/src"]["isSharedOnHomepage"] = False  # the owner unlists the trip
    trip_publishing.listing_changed(db, _trip(db, "src"))
    assert not browse_index.is_listed(_trip(db, copy_id))
    db.store["trips/src"]["isSharedOnHomepage"] = True  # and lists it again
    trip_publishing.listing_changed(db, _trip(db, "src"))
    assert browse_index.is_listed(_trip(db, copy_id))
    db.store["trips/src"].update({"isPublic": False, "isSharedOnHomepage": False})  # private: unlisted too
    trip_publishing.listing_changed(db, _trip(db, "src"))
    copy = _trip(db, copy_id)
    assert not copy.is_public and copy.visibility == "private"


def test_listing_a_trip_already_being_lived_publishes_it_then(db):
    db.store["trips/src"]["isSharedOnHomepage"] = False
    assert trip_publishing.publish(db, "src") is None
    db.store["trips/src"]["isSharedOnHomepage"] = True
    assert trip_publishing.listing_changed(db, _trip(db, "src")) is True
    assert _trip(db, "src").published_as is not None


def test_finishing_the_planning_again_replaces_the_copy_keeping_its_ratings(db):
    first = trip_publishing.publish(db, "src")
    db.store[f"trips/{first}"].update({"ratingSum": 14.0, "ratingCount": 3})  # rated once more in Browse
    db.store[f"trips/{first}/ratings/r3"] = {"stars": 5.0, "updatedAt": NOW}
    db.store["trips/src/days/2026-06-02"]["activities"] = [{"name": "A better afternoon"}]  # replanned
    second = trip_publishing.publish(db, "src")
    assert second != first and f"trips/{first}" not in db.store
    copy = _trip(db, second)
    assert (copy.rating_sum, copy.rating_count) == (14.0, 3)
    assert db.store[f"trips/{second}/days/2026-06-02"]["activities"] == [{"name": "A better afternoon"}]
    assert _trip(db, "src").published_as == second


def test_the_copy_isnt_one_of_the_owners_trips_and_goes_with_the_trip(db, monkeypatch):
    copy_id = trip_publishing.publish(db, "src")
    monkeypatch.setattr(trips_repo, "list_user_trips", lambda _db, _uid: [_trip(db, "src"), _trip(db, copy_id)])
    owner = fakes.COPIER.model_copy(update={"uid": "owner"})
    assert [t.id for t in trips_service.list_user_trips(db, owner)] == ["src"]
    monkeypatch.setattr("app.services.suggestions.mark_stale", lambda *_a, **_k: None)
    trips_service.delete_trip(db, "src", members=["owner"], trip=_trip(db, "src"))
    assert f"trips/{copy_id}" not in db.store and "trips/src" not in db.store


def test_a_published_copy_is_never_published_itself(db):
    copy_id = trip_publishing.publish(db, "src")
    db.store[f"trips/{copy_id}"]["finishedAt"] = NOW
    assert trip_publishing.publish(db, copy_id) is None


def test_starting_the_trip_publishes_it(monkeypatch):
    # Both ways a trip's planning is finished go through it (POST /start here; PUT .../finished the same way).
    from app.tests.test_trip_album import FakeDb as AlbumDb, _trip as album_trip
    from app.tests.test_trip_travel import _start

    published: list[str] = []
    monkeypatch.setattr(trip_publishing, "publish_quietly", lambda _db, trip_id: published.append(trip_id))
    db = AlbumDb()
    album_trip(db, finished=False)
    db.store["trips/t1"]["version"] = 0

    def mutate(_db, trip_id, expected, updated_by, apply, **_kw):  # type: ignore[no-untyped-def]
        db.store[f"trips/{trip_id}"].update(apply(None, None, db.store[f"trips/{trip_id}"]))
        db.store[f"trips/{trip_id}"]["version"] += 1
        return db.store[f"trips/{trip_id}"]["version"]

    from app.repositories import trip_versions

    monkeypatch.setattr(trip_versions, "mutate_trip", mutate)
    from app.dependencies import get_db, optional_profile, require_profile
    from app.main import app

    try:
        assert _start(db).status_code == 200
    finally:
        for dep in (get_db, optional_profile, require_profile):
            app.dependency_overrides.pop(dep, None)
    assert published == ["t1"]


def test_publishing_never_stops_the_trip_from_starting(db, monkeypatch):
    monkeypatch.setattr(trip_publishing, "publish", lambda *_a: (_ for _ in ()).throw(RuntimeError("down")))
    trip_publishing.publish_quietly(db, "src")  # logged, not raised
