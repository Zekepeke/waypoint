"""Copying a trip into your own trips (POST /trips/{tripId}/copy, app/services/trip_copies.py)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.dependencies import get_db
from app.errors import TripTooShort
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import trip_copies

NOW = datetime(2026, 5, 1, tzinfo=timezone.utc)
COPIER = UserOut(uid="copier", username="copier", email="c@example.com", auth_provider="password", created_at=NOW)


# --- A small in-memory Firestore: documents, subcollections, get/set/update/stream and batches ---

class Snap:
    def __init__(self, ref: "Doc") -> None:
        self.id, self.reference = ref.id, ref
        self._data = ref.store.get(ref.path)
        self.exists = self._data is not None

    def to_dict(self) -> Optional[dict[str, Any]]:
        return None if self._data is None else dict(self._data)


class Doc:
    def __init__(self, store: dict[str, dict[str, Any]], path: str) -> None:
        self.store, self.path, self.id = store, path, path.rsplit("/", 1)[-1]

    def collection(self, name: str) -> "Col":
        return Col(self.store, f"{self.path}/{name}")

    def get(self) -> Snap:
        return Snap(self)

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        self.store[self.path] = {**(self.store.get(self.path) or {}), **data} if merge else dict(data)

    def update(self, data: dict[str, Any]) -> None:
        self.store[self.path] = {**self.store[self.path], **data}


class Col:
    _ids = 0

    def __init__(self, store: dict[str, dict[str, Any]], path: str) -> None:
        self.store, self.path = store, path

    def document(self, doc_id: Optional[str] = None) -> Doc:
        if doc_id is None:
            Col._ids += 1
            doc_id = f"new{Col._ids}"
        return Doc(self.store, f"{self.path}/{doc_id}")

    def stream(self):  # type: ignore[no-untyped-def]
        depth = self.path.count("/") + 1
        for path in sorted(self.store):
            if path.startswith(self.path + "/") and path.count("/") == depth:
                yield Snap(Doc(self.store, path))


class Batch:
    def __init__(self) -> None:
        self.ops: list[tuple[Doc, dict[str, Any]]] = []

    def set(self, ref: Doc, data: dict[str, Any]) -> None:
        self.ops.append((ref, data))

    def commit(self) -> None:
        for ref, data in self.ops:
            ref.set(data)


class FakeDb:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, Any]] = {}

    def collection(self, name: str) -> Col:
        return Col(self.store, name)

    def batch(self) -> Batch:
        return Batch()


def _source(db: FakeDb, *, with_plan: bool = True, photo: bool = False) -> TripOut:
    doc = {
        "id": "src", "name": "Five days in Lisbon", "tripType": "destination",
        "startingCity": "Chicago, Illinois", "startingCityPlaceId": "osm_chicago",
        "startDate": "2026-06-01", "endDate": "2026-06-05", "isRoundTrip": False,
        "visibility": "public", "isPublic": True, "isSharedOnHomepage": True, "destinationSummary": "Lisbon, Portugal",
        "description": "Tiles and tarts.", "stops": [{"placeId": "osm_R1", "name": "Lisbon"}],
        "preferences": {"budget": 1200, "styles": ["food"], "suggestHotels": False, "suggestTransport": False},
        "mustVisit": [{"id": "m1", "name": "Belém Tower", "placeId": "p1", "addedBy": "owner", "addedAt": NOW}],
        "tripMembers": {"owner": {"userId": "owner", "role": "owner", "joinedAt": NOW},
                        "friend": {"userId": "friend", "role": "editor", "joinedAt": NOW}},
        "memberIds": ["owner", "friend"],
        "flightRoute": {"hasFlight": True}, "hotelOptions": {"hasHotels": True},
        "derivedStyles": ["sightseeing"],
        "imageUrl": "http://api/trips/src/photo?v=1" if photo else "https://commons/lisbon.jpg",
        "createdAt": NOW, "updatedAt": NOW, "version": 7,
    }
    db.store["trips/src"] = doc
    if with_plan:
        db.store["trips/src/generation/latest"] = {"status": "complete", "generatedAt": NOW,
                                                   "request": {"startDate": "2026-06-01", "endDate": "2026-06-05"}}
        for i in range(5):
            day = f"2026-06-0{i + 1}"
            db.store[f"trips/src/days/{day}"] = {"date": day, "dayIndex": i, "activities": [{"name": f"Visit {i}"}]}
        db.store["trips/src/pool/0"] = {"places": [{"placeId": "p1", "name": "Belém Tower"}]}
    if photo:
        db.store["trips/src/media/cover"] = {"data": b"\xff\xd8\xff", "contentType": "image/jpeg"}
    db.store["trips/src/members/friend"] = {"role": "editor"}
    return TripOut.model_validate(doc)


def test_a_copy_of_the_same_length_takes_the_plan_moved_to_its_dates():
    db = FakeDb()
    copy, plan_copied = trip_copies.copy_trip(db, COPIER, _source(db), start_date=date(2026, 9, 10),
                                              end_date=date(2026, 9, 14), suggest_hotels=True, suggest_transport=False)
    assert plan_copied
    assert copy.name == "Five days in Lisbon (copy)"
    assert (copy.start_date, copy.end_date) == (date(2026, 9, 10), date(2026, 9, 14))
    base = f"trips/{copy.id}"
    days = sorted(p.rsplit("/", 1)[-1] for p in db.store if p.startswith(f"{base}/days/"))
    assert days == [f"2026-09-{d}" for d in range(10, 15)]
    assert db.store[f"{base}/days/2026-09-12"]["activities"] == [{"name": "Visit 2"}]
    assert db.store[f"{base}/generation/latest"]["request"] == {"startDate": "2026-09-10", "endDate": "2026-09-14"}
    assert db.store[f"{base}/generation/latest"]["generatedAt"] == NOW  # when it was planned isn't moved
    assert db.store[f"{base}/pool/0"]["places"][0]["name"] == "Belém Tower"
    assert copy.derived_styles == ["sightseeing"]


def test_the_copy_is_the_callers_own_private_trip_without_the_originals_bookings_or_people():
    db = FakeDb()
    copy, _ = trip_copies.copy_trip(db, COPIER, _source(db), start_date=date(2026, 9, 10),
                                    end_date=date(2026, 9, 14), suggest_hotels=True, suggest_transport=True)
    assert list(copy.trip_members) == ["copier"] and copy.trip_members["copier"].role == "owner"
    assert (copy.is_public, copy.visibility, copy.is_shared_on_homepage) == (False, "private", False)
    assert copy.flight_route is None and copy.hotel_options is None
    assert (copy.preferences.suggest_hotels, copy.preferences.suggest_transport) == (True, True)
    assert copy.preferences.budget == 1200 and copy.description == "Tiles and tarts."
    assert copy.must_visit[0].name == "Belém Tower" and copy.must_visit[0].added_by == "copier"
    assert copy.version == 0
    base = f"trips/{copy.id}"
    assert f"{base}/members/copier" in db.store and f"{base}/members/friend" not in db.store
    assert db.store["trips/src"]["version"] == 7  # the original isn't touched


def test_a_longer_copy_gets_a_new_plan_for_its_dates():
    db = FakeDb()
    copy, plan_copied = trip_copies.copy_trip(db, COPIER, _source(db), start_date=date(2026, 9, 10),
                                              end_date=date(2026, 9, 16), suggest_hotels=False, suggest_transport=False)
    assert not plan_copied
    assert not any(p.startswith(f"trips/{copy.id}/days/") for p in db.store)
    assert copy.derived_styles is None  # worked out from the new plan


def test_a_longer_copy_takes_the_originals_search_so_its_new_plan_needs_no_new_searches():
    db = FakeDb()
    copy, _ = trip_copies.copy_trip(db, COPIER, _source(db), start_date=date(2026, 9, 10),
                                    end_date=date(2026, 9, 16), suggest_hotels=False, suggest_transport=False)
    assert db.store[f"trips/{copy.id}/pool/0"]["places"][0]["name"] == "Belém Tower"
    assert db.store[f"trips/{copy.id}/generation/latest"]["status"] == "complete"


def test_a_new_departure_city_keeps_the_whole_plan():
    db = FakeDb()
    copy, plan_copied = trip_copies.copy_trip(
        db, COPIER, _source(db), start_date=date(2026, 9, 10), end_date=date(2026, 9, 14), suggest_hotels=False,
        suggest_transport=True, starting_city="Boston, Massachusetts", starting_city_place_id="osm_boston")
    assert plan_copied  # the point is the whole trip: only getting there changes
    assert (copy.starting_city, copy.starting_city_place_id) == ("Boston, Massachusetts", "osm_boston")
    base = f"trips/{copy.id}"
    assert [db.store[f"{base}/days/2026-09-{d}"]["activities"] for d in range(10, 15)] == [
        [{"name": f"Visit {i}"}] for i in range(5)]
    assert copy.derived_styles == ["sightseeing"]


def _priced_plan(db: FakeDb, *, side_trips: float = 0.0) -> None:
    """The source's plan as the planner stores it: real days with costs, and getting there from Chicago."""
    from recommendation_system.schemas import Activity, Day

    for i in range(5):
        day = date(2026, 6, i + 1)
        db.store[f"trips/src/days/{day.isoformat()}"] = Day(
            date=day, day_index=i, kind="explore", stop_name="Lisbon",
            activities=[Activity(place_id=f"p{i}", name=f"Visit {i}", category="museum", start_time="10:00",
                                 end_time="11:00", estimated_cost_usd=20.0)],
        ).model_dump(by_alias=True, mode="json")
    note = "Round-trip economy flight, about 6,400 km each way" + (
        "; plus a round-trip flight to the extra destination" if side_trips else "")
    db.store["trips/src/generation/latest"] = {
        "status": "complete", "generatedAt": NOW, "transitPerDayUsd": 10.0,
        "request": {"tripType": "destination", "startDate": "2026-06-01", "endDate": "2026-06-05",
                    "suggestTransport": True, "preferences": {"suggestTransport": True},
                    "departure": {"placeId": "osm_chicago", "name": "Chicago"}, "realFlightCostUsd": 640.0},
        "stops": [{"index": 0, "query": "Lisbon", "name": "Lisbon", "location": {"lat": 38.72, "lng": -9.14},
                   "radiusKm": 8.0}],
        "budget": {"budgetUsd": 3000.0, "status": "within", "totalUsd": 1000.0 + 150 + side_trips, "message": "",
                   "transport": {"kind": "flight", "usd": 1000.0 + side_trips, "distanceKm": 6400, "origin": "Chicago",
                                 "destination": "Lisbon", "note": note, "sideTripsUsd": side_trips},
                   "lodgingPerNightUsd": 120.0},
    }


def _boston():
    from recommendation_system.domain import LatLng, ResolvedStop

    return ResolvedStop(index=-1, query="Boston", name="Boston", place_id="osm_boston",
                        location=LatLng(42.36, -71.06), radius_km=10.0)


def test_a_new_departure_city_prices_getting_there_from_it_and_nothing_else():
    db = FakeDb()
    source = _source(db)
    _priced_plan(db)
    before = {p: dict(v) for p, v in db.store.items() if p.startswith("trips/src/days/")}
    copy, plan_copied = trip_copies.copy_trip(
        db, COPIER, source, start_date=date(2026, 6, 1), end_date=date(2026, 6, 5), suggest_hotels=False,
        suggest_transport=True, starting_city="Boston, Massachusetts", starting_city_place_id="osm_boston",
        departure=_boston())
    assert plan_copied
    base = f"trips/{copy.id}"
    for path, day in before.items():  # every day, every visit and its cost, as it was
        assert db.store[path.replace("trips/src", base)] == day
    latest = db.store[f"{base}/generation/latest"]
    transport = latest["budget"]["transport"]
    assert transport["origin"] == "Boston" and transport["destination"] == "Lisbon"
    assert transport["kind"] == "flight" and 4_800 < transport["distanceKm"] < 5_600  # Boston is nearer than Chicago
    assert transport["usd"] != 1000.0
    # The totals follow: the same visits (5 x $20) and transit (5 x $10), with the new way there.
    # The visits, transit, the new flight, and a room's estimate ($120 a night, one traveler) over the 4 nights.
    lodging = latest["budget"]["lodgingUsd"]
    assert lodging == pytest.approx(120.0 * 4)
    assert latest["budget"]["totalUsd"] == pytest.approx(transport["usd"] + 100 + 50 + lodging)
    assert latest["budget"]["lodgingPerNightUsd"] == 120.0
    assert latest["request"]["departure"] == {"placeId": "osm_boston", "name": "Boston, Massachusetts"}
    assert latest["request"]["realFlightCostUsd"] is None  # Chicago's fare isn't Boston's


def test_a_new_departure_keeps_what_the_side_trips_cost():
    db = FakeDb()
    source = _source(db)
    _priced_plan(db, side_trips=300.0)
    copy, _ = trip_copies.copy_trip(
        db, COPIER, source, start_date=date(2026, 6, 1), end_date=date(2026, 6, 5), suggest_hotels=False,
        suggest_transport=True, starting_city="Boston, Massachusetts", starting_city_place_id="osm_boston",
        departure=_boston())
    transport = db.store[f"trips/{copy.id}/generation/latest"]["budget"]["transport"]
    assert transport["sideTripsUsd"] == 300.0
    assert transport["note"].endswith("; plus a round-trip flight to the extra destination")


def test_a_departure_city_that_cant_be_loaded_leaves_getting_there_out_but_keeps_the_plan():
    db = FakeDb()
    source = _source(db)
    _priced_plan(db)
    copy, plan_copied = trip_copies.copy_trip(
        db, COPIER, source, start_date=date(2026, 6, 1), end_date=date(2026, 6, 5), suggest_hotels=False,
        suggest_transport=True, starting_city="Boston, Massachusetts", starting_city_place_id="osm_boston")
    assert plan_copied
    budget = db.store[f"trips/{copy.id}/generation/latest"]["budget"]
    assert budget["transport"]["kind"] == "none" and budget["totalUsd"] == pytest.approx(150 + budget["lodgingUsd"])


def test_turning_travel_suggestions_off_moves_the_flight_to_the_estimate():
    db = FakeDb()
    source = _source(db)
    _priced_plan(db)
    copy, _ = trip_copies.copy_trip(db, COPIER, source, start_date=date(2026, 6, 1), end_date=date(2026, 6, 5),
                                    suggest_hotels=False, suggest_transport=False)
    budget = db.store[f"trips/{copy.id}/generation/latest"]["budget"]
    assert budget["transport"]["kind"] == "none"
    assert budget["transportEstimate"]["origin"] == "Chicago" and budget["transportEstimate"]["usd"] == 1000.0
    assert budget["totalUsd"] == pytest.approx(150 + budget["lodgingUsd"])


def test_keeping_the_original_departure_keeps_the_plan():
    db = FakeDb()
    copy, plan_copied = trip_copies.copy_trip(
        db, COPIER, _source(db), start_date=date(2026, 9, 10), end_date=date(2026, 9, 14), suggest_hotels=False,
        suggest_transport=True, starting_city="Chicago, Illinois", starting_city_place_id="osm_chicago")
    assert plan_copied and copy.starting_city == "Chicago, Illinois"


def test_a_road_trip_has_no_departure_to_change():
    db = FakeDb()
    source = _source(db)
    db.store["trips/src"]["tripType"] = "road_trip"
    source = source.model_copy(update={"trip_type": "road_trip"})
    copy, plan_copied = trip_copies.copy_trip(
        db, COPIER, source, start_date=date(2026, 9, 10), end_date=date(2026, 9, 14), suggest_hotels=False,
        suggest_transport=False, starting_city="Boston, Massachusetts", starting_city_place_id="osm_boston")
    assert plan_copied and copy.starting_city == "Chicago, Illinois"


def test_a_copy_cant_be_shorter_than_the_original():
    db = FakeDb()
    with pytest.raises(TripTooShort, match="at least 5 days"):
        trip_copies.copy_trip(db, COPIER, _source(db), start_date=date(2026, 9, 10), end_date=date(2026, 9, 13),
                              suggest_hotels=False, suggest_transport=False)


def test_a_trip_photo_of_its_own_is_copied_with_it():
    db = FakeDb()
    copy, _ = trip_copies.copy_trip(db, COPIER, _source(db, photo=True), start_date=date(2026, 9, 10),
                                    end_date=date(2026, 9, 14), suggest_hotels=False, suggest_transport=False)
    assert copy.image_url == f"http://api/trips/{copy.id}/photo?v=1"
    assert db.store[f"trips/{copy.id}/media/cover"]["data"] == b"\xff\xd8\xff"


# --- The endpoint ---

def _call(db: FakeDb, body: dict[str, Any], signed_in: bool = True):
    app.dependency_overrides[get_db] = lambda: db
    if signed_in:
        app.dependency_overrides[dependencies.require_profile] = lambda: COPIER
        app.dependency_overrides[dependencies.optional_profile] = lambda: COPIER
    try:
        return TestClient(app).post("/trips/src/copy", json=body)
    finally:
        app.dependency_overrides.clear()


def test_anyone_signed_in_can_copy_a_public_trip(monkeypatch):
    db = FakeDb()
    _source(db)
    monkeypatch.setattr("app.repositories.trips.get_trip",
                        lambda _db, trip_id: TripOut.model_validate(db.store[f"trips/{trip_id}"]))
    res = _call(db, {"startDate": "2026-09-10", "endDate": "2026-09-14", "suggestHotels": True,
                     "suggestTransport": False})
    assert res.status_code == 201, res.json()
    assert res.json()["planCopied"] is True
    assert res.json()["trip"]["tripMembers"].keys() == {"copier"}


def test_copying_needs_signing_in(monkeypatch):
    db = FakeDb()
    _source(db)
    monkeypatch.setattr("app.repositories.trips.get_trip",
                        lambda _db, trip_id: TripOut.model_validate(db.store[f"trips/{trip_id}"]))
    res = _call(db, {"startDate": "2026-09-10", "endDate": "2026-09-14"}, signed_in=False)
    assert res.status_code == 401  # a public trip can be viewed signed out, but only copied signed in
    assert not any(p.startswith("trips/new") for p in db.store)


def test_too_short_dates_are_refused(monkeypatch):
    db = FakeDb()
    _source(db)
    monkeypatch.setattr("app.repositories.trips.get_trip",
                        lambda _db, trip_id: TripOut.model_validate(db.store[f"trips/{trip_id}"]))
    res = _call(db, {"startDate": "2026-09-10", "endDate": "2026-09-11"})
    assert res.status_code == 422 and res.json()["error"]["code"] == "TRIP_TOO_SHORT"
