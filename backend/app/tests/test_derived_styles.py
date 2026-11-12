"""Trips' derivedStyles: what Browse Trips files a trip made without choosing styles under, and how trips from before
it are converted without anything else about them changing."""

import asyncio
from unittest.mock import MagicMock

import pytest

from app.schemas.trips import TripOut
from app.services import trips as trips_service
from app.tests.test_trips_api import _trip_doc
from recommendation_system.api import service
from recommendation_system.schemas import Activity, Day


def _trip(styles: list[str] | None = None, **fields) -> TripOut:
    doc = dict(_trip_doc("owner-1", is_public=True).to_dict.return_value)
    doc["preferences"] = {"budget": 1000, "styles": styles or [], "tripStyles": styles or []}
    return TripOut.model_validate({**doc, **fields})


def _days() -> list[Day]:
    acts = [Activity(place_id=f"p{i}", name=f"P{i}", category="museum", start_time="10:00", end_time="11:00")
            for i in range(4)]
    return [Day(date="2026-06-01", day_index=0, kind="explore", stop_name="Paris", activities=acts)]


def test_a_legacy_trip_document_still_loads_and_is_marked_as_never_worked_out():
    assert _trip().derived_styles is None  # no derivedStyles field at all
    assert _trip(derivedStyles=[]).derived_styles == []  # worked out, too small to say


@pytest.mark.parametrize(("trip", "styles", "inferred"), [
    (_trip(["food"], derivedStyles=["museums"]), ["food"], False),  # the owner's choice always wins
    (_trip(derivedStyles=["museums", "sightseeing"]), ["museums", "sightseeing"], True),
    (_trip(), [], False),  # a legacy trip not converted yet lists as it always did
    (_trip(derivedStyles=[]), [], False),
])
def test_browse_listings_fall_back_to_the_plans_styles(monkeypatch, trip, styles, inferred):
    monkeypatch.setattr(trips_service.trips_repo, "list_browse_trips_after", lambda _db, _after, _limit: [trip])
    listed = trips_service.list_browse_trips(MagicMock(), 10)[0]
    assert (listed.styles, listed.styles_inferred) == (styles, inferred)


def test_reading_a_legacy_trips_plan_converts_it_and_only_writes_its_styles():
    db = MagicMock()

    async def read() -> None:
        service.convert_legacy_styles(db, _trip(), _days())
        await asyncio.sleep(0.05)  # it's stored after the response

    asyncio.run(read())
    trip_ref = db.collection.return_value.document.return_value
    trip_ref.update.assert_called_once_with({"derivedStyles": ["museums"]})


@pytest.mark.parametrize("stored", [["sightseeing"], []])
def test_a_converted_trip_isnt_written_again_on_read(stored):
    db = MagicMock()

    async def read() -> None:
        service.convert_legacy_styles(db, _trip(derivedStyles=stored, mapPoints=[]), _days())
        await asyncio.sleep(0.05)

    asyncio.run(read())
    db.collection.return_value.document.return_value.update.assert_not_called()


def test_map_points_follow_the_drive_and_stay_small():
    from app.services.trip_preview import MAX_POINTS, map_points

    stop = lambda i, lat, lng: {"index": i, "name": f"S{i}", "location": {"lat": lat, "lng": lng}}
    latest = {"stops": [stop(0, 32.7767, -96.797), stop(1, 34.0522, -118.2437), stop(2, 35.0844, -106.6504)],
              "routeOrder": {"order": [0, 2, 1]}}
    assert map_points(latest, round_trip=False) == [
        {"lat": 32.777, "lng": -96.797}, {"lat": 35.084, "lng": -106.65}, {"lat": 34.052, "lng": -118.244}]
    many = {"stops": [stop(i, 30 + i, -90 - i) for i in range(30)]}
    points = map_points(many, round_trip=False)
    assert len(points) == MAX_POINTS and points[0]["lat"] == 30 and points[-1]["lat"] == 59
    assert map_points({"stops": [{"name": "nowhere"}]}, round_trip=False) == []


def test_reading_a_legacy_trips_plan_stores_its_map_points_too(monkeypatch):
    db = MagicMock()
    monkeypatch.setattr(service.repo, "load_latest", lambda _db, _id: {
        "stops": [{"location": {"lat": 48.8566, "lng": 2.3522}}, {"location": {"lat": 50.85, "lng": 4.35}}]})

    async def read() -> None:
        service.convert_legacy_styles(db, _trip(derivedStyles=["museums"]), _days())  # styles yes, points not yet
        await asyncio.sleep(0.05)

    asyncio.run(read())
    written = db.collection.return_value.document.return_value.update.call_args.args[0]
    assert written["mapPoints"] == [{"lat": 48.857, "lng": 2.352}, {"lat": 50.85, "lng": 4.35}]


def test_listings_carry_the_map_points(monkeypatch):
    trip = _trip(mapPoints=[{"lat": 1.0, "lng": 2.0}])
    monkeypatch.setattr(trips_service.trips_repo, "list_browse_trips_after", lambda _db, _after, _limit: [trip])
    assert trips_service.list_browse_trips(MagicMock(), 10)[0].map_points[0].lat == 1.0
    legacy = _trip()
    from app.services.browse import clear_listing

    clear_listing()  # the listing is kept for a few minutes: read the new one
    monkeypatch.setattr(trips_service.trips_repo, "list_browse_trips_after", lambda _db, _after, _limit: [legacy])
    assert trips_service.list_browse_trips(MagicMock(), 10)[0].map_points == []
