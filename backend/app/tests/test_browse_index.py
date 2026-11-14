"""The browse index and trip previews (app/services/browse_index.py): kept up to date as trips change, read in a few
documents for every Browse Trips page and in one for a trip's preview."""

from __future__ import annotations

import time

from typing import Any, Optional
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_db, optional_profile
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import background, browse, browse_index
from app.tests.test_browse_pages import T0, _trip
from recommendation_system.schemas import TripPlanResponse

DELETE = browse_index.firestore.DELETE_FIELD


# --- A small in-memory Firestore: nested merges, dotted-path updates and deletes, get_all ---

class Snap:
    def __init__(self, store: dict[str, Any], path: str) -> None:
        self.id = path.rsplit("/", 1)[-1]
        self._data = store.get(path)
        self.exists = self._data is not None

    def to_dict(self) -> Optional[dict[str, Any]]:
        return None if self._data is None else _copy(self._data)


def _copy(value: Any) -> Any:
    return {k: _copy(v) for k, v in value.items()} if isinstance(value, dict) else value


def _merge(into: dict[str, Any], data: dict[str, Any]) -> None:
    for key, value in data.items():
        if isinstance(value, dict) and isinstance(into.get(key), dict):
            _merge(into[key], value)
        else:
            into[key] = _copy(value)


class Doc:
    def __init__(self, db: "FakeDb", path: str) -> None:
        self.db, self.path, self.id = db, path, path.rsplit("/", 1)[-1]

    def collection(self, name: str) -> "Col":
        return Col(self.db, f"{self.path}/{name}")

    def get(self, **_: Any) -> Snap:
        self.db.reads.append(self.path)
        return Snap(self.db.store, self.path)

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self.path in self.db.store:
            _merge(self.db.store[self.path], data)
        else:
            self.db.store[self.path] = _copy(data)

    def update(self, data: dict[str, Any]) -> None:
        if self.path not in self.db.store:
            raise KeyError(self.path)  # Firestore: NotFound
        for dotted, value in data.items():
            *parents, last = dotted.replace("`", "").split(".")
            node = self.db.store[self.path]
            for part in parents:
                node = node.setdefault(part, {})
            if value is DELETE:
                node.pop(last, None)
            else:
                node[last] = value

    def delete(self) -> None:
        self.db.store.pop(self.path, None)


class Col:
    def __init__(self, db: "FakeDb", path: str) -> None:
        self.db, self.path = db, path

    def document(self, doc_id: str) -> Doc:
        return Doc(self.db, f"{self.path}/{doc_id}")


class FakeDb:
    def __init__(self) -> None:
        self.store: dict[str, Any] = {}
        self.reads: list[str] = []

    def collection(self, name: str) -> Col:
        return Col(self, name)

    def get_all(self, refs, field_paths=None):  # type: ignore[no-untyped-def]
        return [ref.get() for ref in refs]


def _put(db: FakeDb, trip: TripOut, **changes: Any) -> TripOut:
    trip = trip.model_copy(update=changes)
    db.store[f"trips/{trip.id}"] = trip.model_dump(by_alias=True)
    return trip


BUDGET = {"status": "within", "budgetUsd": 5000, "totalUsd": 1074, "activitiesUsd": 24, "mealsUsd": 20,
          "localTransitUsd": 30, "fitted": False, "days": [], "lodgingIncluded": False, "lodgingEstimateUsd": 240,
          "transport": {"kind": "flight", "usd": 700, "note": ""}, "message": ""}


def _plan(trip_id: str) -> TripPlanResponse:
    return TripPlanResponse.model_validate({
        "tripId": trip_id, "status": "complete", "budget": BUDGET,
        "days": [{"date": "2026-06-01", "dayIndex": 0, "kind": "explore", "stopName": "Lisbon", "activities": [
            {"placeId": "p1", "name": "Belém Tower", "category": "landmark", "startTime": "10:00", "endTime": "11:00"}]}],
    })


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    monkeypatch.setattr(background, "MODE", "inline")

    async def plan_and_route(_db, trip):  # type: ignore[no-untyped-def]
        return _plan(trip.id), None

    monkeypatch.setattr(browse_index, "_plan_and_route", plan_and_route)
    return FakeDb()


def _entries(db: FakeDb) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for n in range(browse_index.CHUNKS):
        found.update((db.store.get(f"{browse_index.INDEX}/chunk-{n}") or {}).get("trips") or {})
    return found


# --- Kept up to date ---

def test_a_listed_trip_gets_a_card_and_a_preview(db):
    trip = _put(db, _trip(1, styles=["food"], budget=1500), daily_cost_usd=80.0)
    browse_index.refresh(db, trip.id)
    card = _entries(db)["t1"]
    assert (card["name"], card["styles"], card["budget"], card["dailyCostUsd"]) == ("Trip 1", ["food"], 1500, 80.0)
    assert "tripMembers" not in card and "preferences" not in card  # only what a stranger may see
    preview = db.store["tripPreviews/t1"]
    assert preview["workspace"]["trip"]["name"] == "Trip 1"
    assert preview["workspace"]["plan"]["days"][0]["activities"][0]["name"] == "Belém Tower"
    assert preview["workspace"]["trip"]["startDate"] == "2000-01-03"  # as a visitor sees it: Day 1, not the date
    assert list(preview["workspace"]["trip"]["tripMembers"]) == ["owner"]  # members' ids aren't shown
    assert preview["memberIds"] == ["o"]


def test_unlisting_takes_the_card_out_and_keeps_the_preview_for_the_link(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    _put(db, trip, is_shared_on_homepage=False)
    browse_index.refresh(db, trip.id)
    assert "t1" not in _entries(db)
    assert "tripPreviews/t1" in db.store  # still public: its link shows the preview


def test_making_it_private_or_deleting_it_takes_both_out(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    _put(db, trip, is_public=False, is_shared_on_homepage=False)
    browse_index.refresh(db, trip.id)
    assert "t1" not in _entries(db) and "tripPreviews/t1" not in db.store

    _put(db, trip)
    browse_index.refresh(db, trip.id)
    del db.store["trips/t1"]
    browse_index.refresh(db, trip.id)
    assert "t1" not in _entries(db) and "tripPreviews/t1" not in db.store


def test_an_owners_edit_reaches_the_card(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    _put(db, trip, name="Lisbon, slowly", description="Tiles and tarts.")
    browse_index.refresh(db, trip.id)
    assert _entries(db)["t1"]["name"] == "Lisbon, slowly"
    assert db.store["tripPreviews/t1"]["workspace"]["trip"]["description"] == "Tiles and tarts."


def test_a_rating_updates_just_the_card_and_preview(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    browse_index.rating_changed(db, trip, 4.5, 3)
    assert (_entries(db)["t1"]["ratingAverage"], _entries(db)["t1"]["ratingCount"]) == (4.5, 3)
    assert _entries(db)["t1"]["name"] == "Trip 1"  # the rest of the card stays
    assert db.store["tripPreviews/t1"]["rating"] == {"average": 4.5, "count": 3}


def test_versioned_edits_and_direct_ones_ask_for_a_refresh(monkeypatch):
    from app.repositories import trip_versions, trips as trips_repo

    asked: list[str] = []
    monkeypatch.setattr(browse_index, "trip_changed", lambda _db, trip_id: asked.append(trip_id))
    monkeypatch.setattr(trip_versions, "_mutate", lambda *a: 2)
    trip_versions.mutate_trip(MagicMock(), "t1", 1, "me", lambda *a: {})
    monkeypatch.setattr(trips_repo, "get_trip", lambda _db, _id: None)
    trips_repo.set_public(MagicMock(), "t2", True, True)
    trips_repo.set_description(MagicMock(), "t3", "New words")
    trips_repo.set_image(MagicMock(), "t4", "https://img")
    trips_repo.delete_trip(MagicMock(), "t5")
    assert asked == ["t1", "t2", "t3", "t4", "t5"]


def test_changes_a_moment_apart_refresh_once_in_the_background(monkeypatch):
    monkeypatch.setattr(background, "MODE", "thread")
    refreshed: list[str] = []
    monkeypatch.setattr(browse_index, "refresh", lambda _db, trip_id: refreshed.append(trip_id))
    monkeypatch.setattr(browse_index, "DEBOUNCE_S", 0.05)
    for _ in range(5):
        browse_index.trip_changed(None, "t1")  # returns at once: nobody waits
    deadline = time.monotonic() + 2
    while not refreshed and time.monotonic() < deadline:
        time.sleep(0.02)
    time.sleep(0.1)
    assert refreshed == ["t1"]


# --- Read in a few documents ---

def test_browse_trips_reads_the_index_not_the_trips(db, monkeypatch):
    for i in range(3):
        browse_index.put_entry(db, _trip(i))
    monkeypatch.setattr(browse.trips_repo, "list_browse_trips_after", lambda *a: pytest.fail("read the trips"))
    db.reads.clear()
    page = browse.sorted_page(db, "all", browse.Filters(), "newest", None)
    assert [t.id for t in page.items] == ["t0", "t1", "t2"]  # newest first
    assert len(db.reads) == browse_index.CHUNKS
    browse.sorted_page(db, "community", browse.Filters(styles=["food"]), "rating_desc", None)
    assert len(db.reads) == browse_index.CHUNKS  # every other page from the listing kept in memory


def test_until_the_index_is_built_the_listed_trips_are_read(db, monkeypatch):
    monkeypatch.setattr(browse.trips_repo, "list_browse_trips_after", lambda _db, _after, _limit: [_trip(7)])
    assert [t.id for t in browse.listing(db)] == ["t7"]


def _rated(trip: TripOut, average: float, count: int = 2) -> TripOut:
    return trip.model_copy(update={"rating_sum": average * count, "rating_count": count})


def test_the_collections_tab_in_one_request(db, monkeypatch):
    browse_index.put_entry(db, _rated(_trip(1, trip_type="road_trip", styles=["roadside"]), 4.8))
    browse_index.put_entry(db, _rated(_trip(2, styles=["food"]), 4.6))
    browse_index.put_entry(db, _trip(3, owner="Waypoint_Originals", styles=["food"]))  # curated: in, unrated
    browse_index.put_entry(db, _rated(_trip(4, styles=["food"]), 4.5))  # a traveler's, rated under 4.6: out
    browse_index.put_entry(db, _trip(5, styles=["food"]))  # a traveler's, not rated yet: out
    app.dependency_overrides[get_db] = lambda: db
    try:
        res = TestClient(app).get("/trips/browse/collections")
    finally:
        app.dependency_overrides.pop(get_db, None)
    assert res.status_code == 200, res.text
    rows = {r["id"]: [t["id"] for t in r["items"]] for r in res.json()["collections"]}
    assert rows["road"] == ["t1"]
    assert sorted(rows["food"]) == ["t2", "t3"]  # curated, and travelers' rated 4.6 or higher
    assert "budget" not in rows and "oceania" not in rows  # empty: left out until a trip fits


def test_a_collections_see_all_page_keeps_to_the_same_trips(db):
    browse_index.put_entry(db, _rated(_trip(1), 4.9))
    browse_index.put_entry(db, _rated(_trip(2), 3.0))
    browse_index.put_entry(db, _trip(3, owner="Waypoint_Originals"))
    page = browse.sorted_page(db, "collection", browse.Filters(styles=["food"]), "rating_desc", None)
    assert [t.id for t in page.items] == ["t1", "t3"]  # the best rated first, then the curated one with no ratings
    everything = browse.sorted_page(db, "all", browse.Filters(styles=["food"]), "rating_desc", None)
    assert len(everything.items) == 3  # the other tabs still list every trip


# --- A trip's preview in one read ---

def _get_preview(db: FakeDb, caller_uid: str = "guest"):  # type: ignore[no-untyped-def]
    caller = UserOut(uid=caller_uid, username="x", email="x@example.com", auth_provider="password", created_at=T0)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[optional_profile] = lambda: caller
    try:
        return TestClient(app).get("/trips/t1/preview")
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(optional_profile, None)


def test_opening_a_trip_is_one_read_of_its_preview(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    db.reads.clear()
    res = _get_preview(db)
    assert res.status_code == 200, res.text
    assert db.reads == ["tripPreviews/t1"]
    body = res.json()
    assert body["trip"]["name"] == "Trip 1" and body["plan"]["days"][0]["activities"][0]["name"] == "Belém Tower"
    assert body["mine"] is False and body["rating"] == {"average": None, "count": 0}
    assert _get_preview(db, "o").json()["mine"] is True


def test_a_trip_without_a_preview_yet_gets_one_kept_for_next_time(db):
    _put(db, _trip(1))
    assert _get_preview(db).status_code == 200
    assert "tripPreviews/t1" in db.store
    db.reads.clear()
    _get_preview(db)
    assert db.reads == ["tripPreviews/t1"]


def test_a_private_trip_has_no_preview_for_a_stranger(db):
    _put(db, _trip(1), is_public=False, is_shared_on_homepage=False, visibility="private")
    assert _get_preview(db).status_code in (403, 404)
    assert "tripPreviews/t1" not in db.store


def test_a_preview_of_an_older_format_is_built_again(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    db.store["tripPreviews/t1"]["format"] = 0
    _put(db, trip, name="Renamed")
    assert _get_preview(db).json()["trip"]["name"] == "Renamed"
    assert db.store["tripPreviews/t1"]["format"] == browse_index.PREVIEW_FORMAT


def test_route_points_are_thinned():
    points = list(range(5000))
    thinned = browse_index._thin(points)
    assert len(thinned) == browse_index.MAX_ROUTE_POINTS and thinned[0] == 0 and thinned[-1] == 4999
    assert browse_index._thin([1, 2]) == [1, 2]


def test_a_road_trips_stored_route_comes_with_its_preview(monkeypatch):
    """A route is kept without its trip's id (services/trips._keep_route); the preview gives it back."""
    import asyncio

    from app.repositories import trips as trips_repo
    from recommendation_system.api import service as recommender_service

    async def plan(_db, trip_id, **_):  # type: ignore[no-untyped-def]
        return _plan(trip_id)

    monkeypatch.setattr(recommender_service, "get_plan_for_trip", plan)
    stored = {"distanceMeters": 1000, "durationSeconds": 600, "durationText": "10m", "distanceText": "1 km",
              "points": [{"lat": 1.0, "lng": 2.0}, {"lat": 1.5, "lng": 2.5}], "stops": []}
    monkeypatch.setattr(trips_repo, "load_saved_route", lambda _db, _id: {"stopsKey": "k", "route": stored})
    _, route = asyncio.run(browse_index._plan_and_route(None, _trip(1, trip_type="road_trip")))
    assert route is not None and route.trip_id == "t1" and len(route.points) == 2


# --- The card's price: what the trip costs, not the budget its owner set ---

def test_a_trips_cost_counts_its_plan_and_the_estimates_it_leaves_out():
    assert browse_index.trip_cost(BUDGET) == 24 + 20 + 30 + 240 + 700
    off = {**BUDGET, "transport": {"kind": "none", "usd": 0}, "transportEstimate": {"kind": "flight", "usd": 500}}
    assert browse_index.trip_cost(off) == 24 + 20 + 30 + 240 + 500  # travel off: its estimate still counts
    assert browse_index.trip_cost({**BUDGET, "lodgingIncluded": True}) == 24 + 20 + 30 + 700
    assert browse_index.trip_cost(None) is None


def test_the_card_carries_the_cost_not_the_owners_budget(db):
    trip = _put(db, _trip(1, budget=5000))
    browse_index.refresh(db, trip.id)
    card = _entries(db)["t1"]
    assert card["costUsd"] == 1014 and card["budget"] == 5000
    assert browse.listing(db)[0].cost_usd == 1014  # sent with the card


def test_price_sorts_by_what_trips_cost(db):
    browse_index.put_entry(db, _trip(1, budget=100), 900)
    browse_index.put_entry(db, _trip(2, budget=9000), 400)
    browse_index.put_entry(db, _trip(3, budget=600))  # no price yet: its budget until there is
    page = browse.sorted_page(db, "all", browse.Filters(), "price_asc", None)
    assert [t.id for t in page.items] == ["t2", "t3", "t1"]


# --- Kept by the CDN: the same for everyone, so most visits never reach the backend ---

def _get(db: FakeDb, url: str, caller_uid: str = "guest"):  # type: ignore[no-untyped-def]
    caller = UserOut(uid=caller_uid, username="x", email="x@example.com", auth_provider="password", created_at=T0)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[optional_profile] = lambda: caller
    try:
        return TestClient(app).get(url)
    finally:
        app.dependency_overrides.pop(get_db, None)
        app.dependency_overrides.pop(optional_profile, None)


@pytest.mark.parametrize("url", ["/trips/browse", "/trips/browse/page?section=community&styles=food",
                                 "/trips/browse/collections"])
def test_browse_trips_responses_are_kept_by_the_cdn(db, url):
    browse_index.put_entry(db, _trip(1))
    res = _get(db, url)
    assert res.status_code == 200, res.text
    assert res.headers["Cache-Control"] == "public, max-age=30, s-maxage=60, stale-while-revalidate=300"


def test_a_preview_is_kept_by_the_cdn_only_signed_out(db):
    trip = _put(db, _trip(1))
    browse_index.refresh(db, trip.id)
    signed_out = _get(db, "/trips/t1/preview")
    assert signed_out.headers["Cache-Control"].startswith("public")
    assert "Authorization" in signed_out.headers["Vary"]  # (compression adds Accept-Encoding)
    signed_in = _get(db, "/trips/t1/preview?viewer=signed-in", "o")
    assert signed_in.headers["Cache-Control"] == "private, no-store"  # it says whether the trip is theirs
    assert signed_in.json()["mine"] is True


def test_suggestions_are_never_kept_by_a_shared_cache(db, monkeypatch):
    from app.services import suggestions

    monkeypatch.setattr(suggestions, "suggestions_for", lambda *a, **k: browse.SuggestedPage([], None, "signed_out"))
    res = _get(db, "/trips/browse/suggested")
    assert "public" not in res.headers.get("Cache-Control", "")


def test_an_error_isnt_kept(db):
    _put(db, _trip(1), is_public=False, is_shared_on_homepage=False, visibility="private")
    res = _get(db, "/trips/t1/preview")
    assert res.status_code in (403, 404) and "public" not in res.headers.get("Cache-Control", "")
