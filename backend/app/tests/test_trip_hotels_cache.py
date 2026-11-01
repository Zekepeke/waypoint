"""GET /trips/{id}/hotels searches once and then serves what it stored, an empty result included (a trip with no
hotels used to be searched again on every request), and profiles are read once per short window."""

from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.repositories import users as users_repo
from app.schemas.hotels import HotelSearchResponse
from app.schemas.trips import TripMember, TripOut, TripPreferencesOut
from app.schemas.users import UserOut

USER = UserOut(uid="owner-1", username="ryan_s", email="owner-1@example.com", auth_provider="password",
               created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))


def _trip(**extra: Any) -> TripOut:
    return TripOut(
        id="trip-1", name="Paris", trip_type="destination", start_date=date(2026, 6, 1), end_date=date(2026, 6, 4),
        is_round_trip=False, visibility="private", destination_summary="Paris, France",
        primary_destination="Paris, France", preferences=TripPreferencesOut(budget=1500),
        trip_members={"owner-1": TripMember(role="owner", joined_at=datetime.now(timezone.utc))},
        created_at=datetime.now(timezone.utc), updated_at=datetime.now(timezone.utc), **extra,
    )


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> Any:
    state: dict[str, Any] = {"trip": _trip(), "searches": 0}
    db = MagicMock()

    def stored(payload: dict[str, Any], merge: bool = False) -> None:
        state["trip"] = state["trip"].model_copy(update={
            "hotel_options": HotelSearchResponse.model_validate(payload["hotelOptions"])})

    db.collection.return_value.document.return_value.set.side_effect = stored

    async def search(**kwargs: Any) -> HotelSearchResponse:
        state["searches"] += 1
        return HotelSearchResponse(has_hotels=False, destination=kwargs["destination"],
                                   check_in_date=kwargs["check_in_date"], check_out_date=kwargs["check_out_date"],
                                   fallback_reason="No hotels found")

    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db_, trip_id: state["trip"])
    monkeypatch.setattr("app.routers.trips.search_destination_hotels", search)
    app.dependency_overrides[dependencies.require_profile] = lambda: USER
    app.dependency_overrides[dependencies.optional_profile] = lambda: USER
    app.dependency_overrides[get_db] = lambda: db
    yield TestClient(app), state
    app.dependency_overrides.clear()


def test_a_saved_trip_is_searched_by_its_destination(api: Any, monkeypatch: pytest.MonkeyPatch) -> None:
    client, state = api
    asked: list[str] = []

    async def search(**kwargs: Any) -> HotelSearchResponse:
        asked.append(kwargs["destination"])
        return HotelSearchResponse(has_hotels=False)

    monkeypatch.setattr("app.routers.trips.search_destination_hotels", search)
    client.get("/trips/trip-1/hotels")
    assert asked == ["Paris, France"]


def test_a_trip_with_no_hotels_is_searched_once(api: Any) -> None:
    client, state = api
    for _ in range(3):
        res = client.get("/trips/trip-1/hotels")
        assert res.status_code == 200 and res.json()["hasHotels"] is False
    assert state["searches"] == 1


def test_new_dates_search_again(api: Any) -> None:
    client, state = api
    client.get("/trips/trip-1/hotels")
    state["trip"] = state["trip"].model_copy(update={"start_date": date(2026, 7, 1), "end_date": date(2026, 7, 4)})
    client.get("/trips/trip-1/hotels")
    assert state["searches"] == 2


def test_a_profile_is_read_once_until_it_changes() -> None:
    db = MagicMock()
    doc = db.collection.return_value.document.return_value
    doc.get.return_value.exists = True
    doc.get.return_value.to_dict.return_value = {
        "username": "ryan_s", "email": "owner-1@example.com", "authProvider": "password",
        "createdAt": datetime(2026, 1, 1, tzinfo=timezone.utc)}
    assert users_repo.get_user(db, "owner-1") is not None
    assert users_repo.get_user(db, "owner-1") is not None
    assert doc.get.call_count == 1
    users_repo.forget_profile("owner-1")  # what every write to users/* does
    users_repo.get_user(db, "owner-1")
    assert doc.get.call_count == 2
