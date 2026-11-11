"""Browse Trips a page at a time (app/services/browse.py, GET /trips/browse/page and /trips/browse/suggested)."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Optional
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_db
from app.main import app
from app.rate_limit import limit_places_optional
from app.schemas.trips import TripOut
from app.schemas.users import UserOut, UserPreferences
from app.services import browse

T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _trip(i: int, *, owner: str = "maria", where: str = "Lisbon, Portugal", styles: Optional[list[str]] = None,
          budget: Optional[float] = None, trip_type: str = "destination") -> TripOut:
    return TripOut.model_validate({
        "id": f"t{i}", "name": f"Trip {i}", "tripType": trip_type, "startDate": "2026-06-01", "endDate": "2026-06-05",
        "isRoundTrip": False, "visibility": "public", "isPublic": True, "isSharedOnHomepage": True,
        "destinationSummary": where,
        "preferences": {"styles": styles or ["food"], "tripStyles": styles or ["food"], "budget": budget},
        "tripMembers": {"o": {"userId": "o", "username": owner, "role": "owner", "joinedAt": T0}},
        "createdAt": T0, "updatedAt": T0 - timedelta(hours=i),  # t0 newest
    })


@pytest.fixture
def listed(monkeypatch):
    """The listed trips, served newest first a batch at a time, as Firestore would."""
    trips: list[TripOut] = []
    reads: list[int] = []

    def after(_db, when, limit):
        newer_first = sorted(trips, key=lambda t: t.updated_at, reverse=True)
        batch = [t for t in newer_first if when is None or t.updated_at < when][:limit]
        reads.append(len(batch))
        return batch

    monkeypatch.setattr(browse.trips_repo, "list_browse_trips_after", after)
    monkeypatch.setattr(browse.trips_repo, "list_user_trips", lambda _db, _uid: [])
    browse.clear_listing()
    yield trips, reads
    browse.clear_listing()


def test_a_page_is_12_trips_and_the_next_carries_on_from_it(listed):
    trips, reads = listed
    trips += [_trip(i) for i in range(30)]
    first = browse.browse_page(None, "all", browse.Filters(), None)
    assert [t.id for t in first.items] == [f"t{i}" for i in range(12)]
    assert len(reads) == 1  # one batch read for the page
    second = browse.browse_page(None, "all", browse.Filters(), first.next_cursor)
    assert [t.id for t in second.items] == [f"t{i}" for i in range(12, 24)]
    third = browse.browse_page(None, "all", browse.Filters(), second.next_cursor)
    assert [t.id for t in third.items] == [f"t{i}" for i in range(24, 30)] and third.next_cursor is None


def test_sections_search_and_filters_are_applied_on_the_server(listed):
    trips, _ = listed
    trips += [
        _trip(0, owner="Waypoint_Originals", where="Kyoto, Japan", styles=["museums"]),
        _trip(1, where="Paris, France", styles=["museums"], budget=2000),
        _trip(2, where="Austin, TX", styles=["food"], budget=400),
    ]
    page = lambda section="all", **f: [t.id for t in browse.browse_page(None, section, browse.Filters(**f), None).items]
    assert page("curated") == ["t0"]
    assert page("community") == ["t1", "t2"]
    assert page(q="paris") == ["t1"]
    assert page(region="asia") == ["t0"]
    assert page(region="north-america") == ["t2"]
    assert page(styles=["museums"]) == ["t0", "t1"]
    assert page(budget="budget") == ["t2"]  # $400 in all
    assert page(budget="moderate") == ["t1"]  # $2,000 in all


def test_a_search_matching_little_keeps_reading_until_a_page_fills(listed):
    trips, reads = listed
    trips += [_trip(i, where="Lisbon, Portugal" if i % 10 else "Kyoto, Japan") for i in range(100)]
    page = browse.browse_page(None, "all", browse.Filters(q="kyoto"), None)
    assert [t.id for t in page.items] == [f"t{i}" for i in range(0, 100, 10)]
    assert page.next_cursor is None and len(reads) == 3


@pytest.mark.parametrize(("summary", "regions"), [
    ("Palermo, SIC, Italy → Milan, LOM, Italy", {"europe"}),
    ("Chicago, Illinois", {"north-america"}),
    ("Cancún, ROO, Mexico", {"north-america"}),
    ("Glasgow, Scotland, United Kingdom", {"europe"}),
    ("Cusco, Peru", {"latin-america"}),
    ("Florence → Naples", set()),
])
def test_regions_as_the_page_read_them(summary, regions):
    assert browse.trip_regions(summary) == regions


def test_the_endpoints_answer_a_page(listed):
    trips, _ = listed
    trips += [_trip(i) for i in range(14)]
    app.dependency_overrides[get_db] = lambda: MagicMock()
    app.dependency_overrides[limit_places_optional] = lambda: UserOut(
        uid="guest", username="guest", email="", auth_provider="password", created_at=T0)
    try:
        client = TestClient(app)
        res = client.get("/trips/browse/page", params={"section": "community", "limit": 12})
        assert res.status_code == 200, res.json()
        body = res.json()
        assert len(body["items"]) == 12 and body["nextCursor"]
        more = client.get("/trips/browse/page", params={"section": "community", "cursor": body["nextCursor"]}).json()
        assert [t["id"] for t in more["items"]] == ["t12", "t13"] and more["nextCursor"] is None
        browse.clear_listing()
        sug = client.get("/trips/browse/suggested").json()
        # No curated trips listed here: the newest community ones stand in.
        assert sug["why"] == "signed_out" and len(sug["items"]) == 6
        assert sug["items"][0]["reason"] == "Recently shared by @maria"
    finally:
        app.dependency_overrides.clear()


def test_trips_can_be_filtered_by_length(listed):
    trips, _ = listed
    lengths = {0: 2, 1: 5, 2: 10, 3: 30}
    for i, days in lengths.items():
        t = _trip(i)
        trips.append(t.model_copy(update={"end_date": t.start_date + timedelta(days=days - 1)}))
    page = lambda **f: [t.id for t in browse.browse_page(None, "all", browse.Filters(**f), None).items]
    assert page(min_days=5) == ["t1", "t2", "t3"]
    assert page(max_days=5) == ["t0", "t1"]
    assert page(min_days=5, max_days=10) == ["t1", "t2"]
    assert page(min_days=30, max_days=30) == ["t3"]


def test_the_length_filter_is_limited_to_a_month(listed):
    from fastapi.testclient import TestClient

    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        assert TestClient(app).get("/trips/browse/page", params={"maxDays": 31}).status_code == 422
        assert TestClient(app).get("/trips/browse/page", params={"minDays": 3, "maxDays": 7}).status_code == 200
    finally:
        app.dependency_overrides.clear()
