from datetime import date, datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
from app.schemas.trips import TripMember, TripOut, TripPreferencesOut
from app.schemas.users import UserOut


def make_profile(uid: str = "uid-1", username: str = "jianing") -> UserOut:
    return UserOut(
        uid=uid,
        username=username,
        email=f"{uid}@example.com",
        auth_provider="password",
        photo_url=None,
        created_at=datetime.now(timezone.utc),
    )


def test_post_trip_without_token_is_401():
    client = TestClient(app)
    res = client.post("/trips", json={
        "name": "Summer in Spain",
        "tripType": "destination",
        "startDate": "2026-06-15",
        "endDate": "2026-06-22",
        "primaryDestination": "Barcelona, Spain",
        "preferences": {"budget": 3000},
    })
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_missing_budget_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.post("/trips", json={
            "name": "Trip Without Budget",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
            "primaryDestination": "Barcelona, Spain",
        })
        assert res.status_code == 422
        data = res.json()
        assert "budget" in data["error"]["message"].lower()
    finally:
        app.dependency_overrides.clear()


def test_missing_name_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.post("/trips", json={
            "name": "   ",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
            "primaryDestination": "Barcelona, Spain",
            "preferences": {"budget": 2000},
        })
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_invalid_dates_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.post("/trips", json={
            "name": "Invalid Dates Trip",
            "tripType": "destination",
            "startDate": "2026-06-22",
            "endDate": "2026-06-15",
            "primaryDestination": "Barcelona, Spain",
        })
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_destination_trip_without_destination_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.post("/trips", json={
            "name": "Missing Destination Trip",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
        })
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_road_trip_without_cities_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.post("/trips", json={
            "name": "Road Trip Missing Cities",
            "tripType": "road_trip",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
        })
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_create_destination_trip_success():
    client = TestClient(app)
    user = make_profile()
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    # Mock Firestore db
    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-test-123"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "name": "Summer in Spain",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
            "primaryDestination": "Barcelona, Spain",
            "additionalStops": ["Girona", "Montserrat"],
            "preferences": {
                "budget": 4500,
                "pace": "moderate",
                "tripStyles": ["Sightseeing", "Food"],
            },
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["id"] == "trip-test-123"
        assert data["name"] == "Summer in Spain"
        assert data["tripType"] == "destination"
        assert data["destinationSummary"] == "Barcelona, Spain"
        assert data["primaryDestination"] == "Barcelona, Spain"
        assert data["additionalStops"] == ["Girona", "Montserrat"]
        assert "ownerId" not in data
        assert "ownerUsername" not in data
        assert user.uid in data["tripMembers"]
        owner_member = data["tripMembers"][user.uid]
        assert owner_member["role"] == "owner"
        assert owner_member["sharingLocation"] is False
        assert owner_member["lastLatitude"] is None
        assert owner_member["lastLongitude"] is None
        assert "joinedAt" in owner_member
        assert data["preferences"]["budget"] == 4500
        assert data["preferences"]["pace"] == "moderate"

        # Verify batch committed
        mock_batch.commit.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def _unconfigured_places_service():
    """A PlacesService with no API keys, so creating a trip never reaches the real Geoapify or Mapbox: stops resolve
    from the built-in city coordinates and the live route check is skipped, as on a server with no keys."""
    from app.services.places import PlacesService

    return PlacesService(geoapify_key=None, mapbox_token=None)


def test_create_road_trip_success():
    client = TestClient(app)
    user = make_profile()
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[dependencies.get_places_service] = _unconfigured_places_service

    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-road-456"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "name": "Southern Road Trip",
            "tripType": "road_trip",
            "startDate": "2026-07-01",
            "endDate": "2026-07-07",
            "startingCity": "Nashville, TN",
            "endingCity": "New Orleans, LA",
            "stopsAlongWay": ["Memphis, TN", "Jackson, MS"],
            "preferences": {
                "budget": 3000,
                "pace": "packed",
                "detourKm": 25,
            },
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["id"] == "trip-road-456"
        assert data["name"] == "Southern Road Trip"
        assert data["tripType"] == "road_trip"
        assert data["startingCity"] == "Nashville, TN"
        assert data["endingCity"] == "New Orleans, LA"
        assert data["destinationSummary"] == "Nashville, TN → New Orleans, LA"
        assert data["stopsAlongWay"] == ["Memphis, TN", "Jackson, MS"]
        assert "ownerId" not in data
        assert "ownerUsername" not in data
        assert user.uid in data["tripMembers"]
        assert data["tripMembers"][user.uid]["role"] == "owner"
        assert data["preferences"]["detourKm"] == 25
        assert data["preferences"]["pace"] == "packed"
    finally:
        app.dependency_overrides.clear()


def test_trip_preferences_fields():
    client = TestClient(app)
    user = make_profile(uid="user-pref-1", username="traveler")
    app.dependency_overrides[dependencies.require_profile] = lambda: user


    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-pref-789"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "name": "Full Preferences Trip",
            "tripType": "destination",
            "startDate": "2026-08-01",
            "endDate": "2026-08-10",
            "primaryDestination": "Tokyo, Japan",
            "preferences": {
                "budget": 5000,
                "pace": "relaxed",
                "tripStyles": ["cultural", "foodie"],
                "maxOffPathMiles": 15.5,
                "preferredAirline": "Delta",
                "preferredHotel": "Hilton",
                "suggestHotels": True,
                "suggestTransport": False,
            },
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201
        data = res.json()
        pref = data["preferences"]
        assert pref["budget"] == 5000.0
        assert pref["pace"] == "relaxed"
        assert pref["tripStyles"] == ["cultural", "foodie"]
        assert pref["maxOffPathMiles"] == 15.5
        assert pref["preferredAirline"] == "Delta"
        assert pref["preferredHotel"] == "Hilton"
        assert pref["suggestHotels"] is True
        assert pref["suggestTransport"] is False
    finally:
        app.dependency_overrides.clear()


def test_get_trip_as_member_success():
    client = TestClient(app)
    user = make_profile(uid="user-1")
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "id": "trip-1",
        "name": "Member Trip",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "private",
        "destinationSummary": "Paris, France",
        "preferences": {"budget": 1000},
        "tripMembers": {
            "user-1": {
                "role": "owner",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
                "sharingLocation": False,
                "lastLatitude": None,
                "lastLongitude": None,
            }
        },
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/trips/trip-1")
        assert res.status_code == 200
        data = res.json()
        assert data["id"] == "trip-1"
        assert "ownerId" not in data
        assert "ownerUsername" not in data
        assert "user-1" in data["tripMembers"]
        assert data["tripMembers"]["user-1"]["role"] == "owner"
    finally:
        app.dependency_overrides.clear()


def test_get_private_trip_as_non_member_forbidden():
    client = TestClient(app)
    user = make_profile(uid="intruder")
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "id": "trip-secret",
        "name": "Secret Trip",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "private",
        "destinationSummary": "Secret Island",
        "preferences": {"budget": 1000},
        "tripMembers": {
            "other-user": {
                "role": "owner",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
                "sharingLocation": False,
                "lastLatitude": None,
                "lastLongitude": None,
            }
        },
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/trips/trip-secret")
        assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_as_owner_success():
    client = TestClient(app)
    user = make_profile(uid="user-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "id": "trip-del-1",
        "name": "Trip to Delete",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "private",
        "destinationSummary": "Rome, Italy",
        "preferences": {"budget": 1000},
        "tripMembers": {
            "user-1": {
                "role": "owner",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
                "sharingLocation": False,
                "lastLatitude": None,
                "lastLongitude": None,
            }
        },
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.delete("/trips/trip-del-1")
        assert res.status_code == 204
        mock_db.recursive_delete.assert_called_once_with(mock_db.collection.return_value.document.return_value)
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_as_non_member_forbidden():
    client = TestClient(app)
    user = make_profile(uid="intruder")
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "id": "trip-del-2",
        "name": "Trip to Delete",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "private",
        "destinationSummary": "Rome, Italy",
        "preferences": {"budget": 1000},
        "tripMembers": {
            "user-1": {
                "role": "owner",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
                "sharingLocation": False,
                "lastLatitude": None,
                "lastLongitude": None,
            }
        },
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.delete("/trips/trip-del-2")
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "not_a_member"
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_not_found():
    client = TestClient(app)
    user = make_profile(uid="user-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = False
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.delete("/trips/non-existent")
        assert res.status_code == 404
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_as_editor_forbidden():
    client = TestClient(app)
    user = make_profile(uid="editor-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    mock_db = MagicMock()
    mock_doc = MagicMock()
    mock_doc.exists = True
    mock_doc.to_dict.return_value = {
        "id": "trip-del-editor",
        "name": "Trip to Delete",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "private",
        "destinationSummary": "Rome, Italy",
        "preferences": {"budget": 1000},
        "tripMembers": {
            "owner-1": {
                "role": "owner",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
            },
            "editor-1": {
                "role": "editor",
                "joinedAt": datetime.now(timezone.utc).isoformat(),
            },
        },
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    mock_db.collection.return_value.document.return_value.get.return_value = mock_doc
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.delete("/trips/trip-del-editor")
        assert res.status_code == 403
        assert res.json()["error"]["code"] == "owner_only"
    finally:
        app.dependency_overrides.clear()


def test_remove_trip_member_success(monkeypatch):
    from app.services import trips as trips_service

    client = TestClient(app)
    owner = make_profile(uid="owner-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()

    dummy_trip = TripOut(
        id="trip-share-1",
        name="Shared Trip",
        trip_type="destination",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 10),
        is_round_trip=False,
        visibility="private",
        destination_summary="Paris, France",
        preferences=TripPreferencesOut(budget=1500),
        trip_members={
            "owner-1": TripMember(role="owner", joined_at=datetime.now(timezone.utc)),
        },
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: dummy_trip)
    monkeypatch.setattr(trips_service, "remove_trip_member", lambda db, caller, trip, target: dummy_trip)

    try:
        res = client.delete("/trips/trip-share-1/members/new-user")
        assert res.status_code == 200
        data = res.json()
        assert "new-user" not in data["tripMembers"]
    finally:
        app.dependency_overrides.clear()


def test_post_trip_with_place_ids_stores_and_returns_place_ids():
    client = TestClient(app)
    user = make_profile(uid="user-place-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[dependencies.optional_profile] = lambda: user
    app.dependency_overrides[dependencies.get_places_service] = _unconfigured_places_service

    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-places-123"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch
    app.dependency_overrides[get_db] = lambda: mock_db

    try:
        payload = {
            "name": "Barcelona Journey",
            "tripType": "destination",
            "startDate": "2026-07-01",
            "endDate": "2026-07-08",
            "primaryDestination": "Barcelona, Spain",
            "primaryDestinationPlaceId": "ChIJ5TCOcRaYpBIRCmZHTz37sEQ",
            "additionalStops": ["Girona"],
            "additionalStopPlaceIds": ["ChIJ17m25hUeuxIRq73T6zN52-Q"],
            "verifiedStops": [
                {
                    "place_id": "ChIJ5TCOcRaYpBIRCmZHTz37sEQ",
                    "name": "Barcelona",
                    "description": "Barcelona, Spain",
                    "types": ["locality", "political"],
                }
            ],
            "preferences": {"budget": 2500, "pace": "moderate"},
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["primaryDestinationPlaceId"] == "ChIJ5TCOcRaYpBIRCmZHTz37sEQ"
        assert data["additionalStopPlaceIds"] == ["ChIJ17m25hUeuxIRq73T6zN52-Q"]
        assert len(data["verifiedStops"]) == 1
        assert data["verifiedStops"][0]["placeId"] == "ChIJ5TCOcRaYpBIRCmZHTz37sEQ"
    finally:
        app.dependency_overrides.clear()


def test_locations_autocomplete_endpoint_with_auth():
    from recommendation_system.api.dependencies import get_places_client
    from recommendation_system.tests.fakes.places import FakePlacesClient

    client = TestClient(app)
    user = make_profile(uid="user-auto-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_places_client] = lambda: FakePlacesClient()  # no live API calls in tests

    try:
        res = client.get("/locations/autocomplete", params={"q": "Barc"})
        assert res.status_code == 200
        data = res.json()
        assert "items" in data
        assert any(item["name"] == "Barcelona" for item in data["items"])
        assert any("placeId" in item for item in data["items"])
    finally:
        app.dependency_overrides.clear()


def test_create_trip_with_public_and_sharing_fields():
    client = TestClient(app)
    user = make_profile(uid="user-sharing-1")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-shared-001"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch
    app.dependency_overrides[get_db] = lambda: mock_db

    try:
        payload = {
            "name": "Public Shared Trip",
            "tripType": "destination",
            "startDate": "2026-08-01",
            "endDate": "2026-08-07",
            "primaryDestination": "Rome, Italy",
            "isPublic": True,
            "sharedUserIds": ["user-friend-1", "user-friend-2"],
            "isSharedOnHomepage": True,
            "preferences": {"budget": 2000},
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201
        data = res.json()
        assert data["isPublic"] is True
        assert data["visibility"] == "public"
        # Named users are invited, not added: the creator is the only member until they accept.
        assert data["sharedUserIds"] == []
        assert data["isSharedOnHomepage"] is True
        assert len(data["tripMembers"]) == 1
    finally:
        app.dependency_overrides.clear()


def test_get_trip_plan_endpoint(monkeypatch):
    from recommendation_system.schemas import TripPlanResponse

    client = TestClient(app)
    user = make_profile(uid="user-plan-1")
    app.dependency_overrides[dependencies.optional_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: MagicMock()

    mock_trip = MagicMock()
    mock_trip.is_public = True
    mock_trip.visibility = "public"
    mock_trip.trip_members = {user.uid: MagicMock()}
    mock_trip.shared_user_ids = []

    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: mock_trip)
    monkeypatch.setattr(
        "recommendation_system.api.service.get_plan_for_trip",
        lambda db, tid: TripPlanResponse(
            trip_id="trip-plan-123",
            status="complete",
            days=[],
            legs=[],
            stops=[],
            suggestions=[],
        ),
    )

    try:
        res = client.get("/trips/trip-plan-123/plan")
        assert res.status_code == 200
        data = res.json()
        assert data["tripId"] == "trip-plan-123"
        assert data["status"] == "complete"
    finally:
        app.dependency_overrides.clear()


def test_get_trip_route_endpoints_and_access(monkeypatch):
    import json
    import httpx
    from app.services.places import PlacesService
    from app.schemas.trips import PlaceItem, TripOut

    client = TestClient(app)
    owner = make_profile(uid="route-owner-1")
    stranger = make_profile(uid="stranger-1")
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()

    mock_trip = MagicMock()
    mock_trip.id = "trip-route-001"
    mock_trip.name = "Midwest Route Trip"
    mock_trip.trip_type = "road_trip"
    mock_trip.visibility = "private"
    mock_trip.is_public = False
    mock_trip.shared_user_ids = []
    mock_trip.stops = [
        PlaceItem(place_id="place-chicago", name="Chicago, IL"),
        PlaceItem(place_id="place-southbend", name="South Bend, IN"),
        PlaceItem(place_id="place-detroit", name="Detroit, MI"),
    ]
    mock_trip.trip_members = {owner.uid: MagicMock(role="owner")}

    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: mock_trip if tid == "trip-route-001" else None)
    monkeypatch.setattr(
        "recommendation_system.storage.repository.load_latest",
        lambda db, tid: {
            "status": "complete",
            "stops": [
                {"name": "Chicago, IL", "placeId": "place-chicago", "location": {"lat": 41.8781, "lng": -87.6298}},
                {"name": "South Bend, IN", "placeId": "place-southbend", "location": {"lat": 41.6764, "lng": -86.2520}},
                {"name": "Detroit, MI", "placeId": "place-detroit", "location": {"lat": 42.3314, "lng": -83.0458}},
            ],
        },
    )

    mock_routes_resp = {
        "code": "Ok",
        "routes": [
            {
                "geometry": "_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI",  # polyline6 of Google's documented example
                "legs": [{"distance": 150000, "duration": 6000}, {"distance": 306000, "duration": 10200}],
            }
        ],
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.mapbox.com"
        assert request.url.params["access_token"] == "fake-mapbox-token"
        assert request.url.path.count(";") == 2  # three stops in one request
        return httpx.Response(200, json=mock_routes_resp)

    transport = httpx.MockTransport(mock_handler)
    mock_places_service = PlacesService(geoapify_key="fake-geoapify-key", mapbox_token="fake-mapbox-token",
                                        client=httpx.AsyncClient(transport=transport))
    app.dependency_overrides[dependencies.get_places_service] = lambda: mock_places_service

    try:
        # 1. Test GET /trips/{trip_id}/route (path param)
        res_path = client.get("/trips/trip-route-001/route")
        assert res_path.status_code == 200
        data_path = res_path.json()
        assert data_path["tripId"] == "trip-route-001"
        assert data_path["distanceMeters"] == 456000
        assert data_path["durationSeconds"] == 16200
        assert data_path["durationText"] == "4h 30m"
        assert len(data_path["stops"]) == 3
        assert len(data_path["points"]) > 0

        # 2. Test GET /trips/route?trip_id={trip_id} (query param)
        res_query = client.get("/trips/route?trip_id=trip-route-001")
        assert res_query.status_code == 200
        data_query = res_query.json()
        assert data_query["tripId"] == "trip-route-001"
        assert data_query["distanceMeters"] == 456000

        # 3. Test GET /places/route?trip_id={trip_id} (query param)
        res_places = client.get("/places/route?trip_id=trip-route-001")
        assert res_places.status_code == 200
        data_places = res_places.json()
        assert data_places["tripId"] == "trip-route-001"
        assert data_places["distanceMeters"] == 456000

        # 4. Test 403 access denied for unauthorized stranger on private trip
        app.dependency_overrides[dependencies.optional_profile] = lambda: stranger
        res_denied = client.get("/trips/trip-route-001/route")
        assert res_denied.status_code == 403
        assert res_denied.json()["error"]["code"] == "not_a_member"

        # 5. Test 404 for nonexistent trip
        res_404 = client.get("/trips/nonexistent-trip-id/route")
        assert res_404.status_code == 404
        assert res_404.json()["error"]["code"] == "TRIP_NOT_FOUND"
    finally:
        app.dependency_overrides.clear()


def _offline_places_service():
    """A PlacesService whose every request fails at once, so a test never reaches the real Geoapify or Mapbox."""
    import httpx
    from app.services.places import PlacesService

    async def refuse(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503, json={"message": "offline in tests"})

    return PlacesService(geoapify_key="fake-geo", mapbox_token="fake-mapbox",
                         client=httpx.AsyncClient(transport=httpx.MockTransport(refuse)))


def test_get_trip_route_requires_at_least_two_stops(monkeypatch):
    from app.schemas.trips import PlaceItem, TripOut

    client = TestClient(app)
    owner = make_profile(uid="single-stop-owner")
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()

    mock_trip = MagicMock()
    mock_trip.id = "single-stop-trip"
    mock_trip.name = "Single Stop Trip"
    mock_trip.trip_type = "destination"
    mock_trip.visibility = "public"
    mock_trip.is_public = True
    mock_trip.shared_user_ids = []
    mock_trip.stops = [PlaceItem(place_id="p1", name="Only One Stop")]
    mock_trip.trip_members = {owner.uid: MagicMock(role="owner")}

    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: mock_trip)
    monkeypatch.setattr("recommendation_system.storage.repository.load_latest", lambda db, tid: None)
    app.dependency_overrides[dependencies.get_places_service] = lambda: _offline_places_service()

    try:
        res = client.get("/trips/single-stop-trip/route")
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "ROUTE_NOT_COMPUTABLE"
    finally:
        app.dependency_overrides.clear()


def test_list_trips_without_token_is_401():
    client = TestClient(app)
    res = client.get("/trips")
    assert res.status_code == 401
    assert res.json()["error"]["code"] == "MISSING_TOKEN"


def test_list_trips_returns_user_trips(monkeypatch):
    client = TestClient(app)
    caller = make_profile(uid="user-123")
    app.dependency_overrides[dependencies.require_profile] = lambda: caller
    app.dependency_overrides[get_db] = lambda: MagicMock()

    now = datetime.now(timezone.utc)
    mock_trip = TripOut(
        id="trip-user-123",
        name="My Paris Trip",
        trip_type="destination",
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 10),
        is_round_trip=False,
        round_trip=False,
        visibility="private",
        is_public=False,
        shared_user_ids=[],
        is_shared_on_homepage=False,
        destination_summary="Paris, France",
        primary_destination="Paris, France",
        preferences=TripPreferencesOut(
            budget=2500,
            pace="moderate",
            trip_styles=["cultural"],
        ),
        trip_members={caller.uid: TripMember(role="owner", joined_at=now)},
        created_at=now,
        updated_at=now,
    )

    monkeypatch.setattr("app.repositories.trips.list_user_trips", lambda db, uid: [mock_trip] if uid == "user-123" else [])

    try:
        res = client.get("/trips")
        assert res.status_code == 200
        data = res.json()
        assert len(data) == 1
        assert data[0]["id"] == "trip-user-123"
        assert data[0]["name"] == "My Paris Trip"
    finally:
        app.dependency_overrides.clear()

def test_post_places_route_takes_the_frontend_stop_shape():
    """POST /places/route with {latitude, longitude} stops (what TripMap sends) returns the drawn route."""
    import httpx

    from app.services.places import PlacesService
    from recommendation_system import geo
    from recommendation_system.domain import LatLng

    line = [LatLng(41.8781, -87.6298), LatLng(41.6764, -86.2520), LatLng(42.3314, -83.0458)]

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.count(";") == 2
        return httpx.Response(200, json={"code": "Ok", "routes": [{
            "geometry": geo.encode_polyline(line, 6),
            "legs": [{"distance": 150000, "duration": 6000}, {"distance": 306000, "duration": 10200}],
        }]})

    service = PlacesService(geoapify_key="k", mapbox_token="m",
                            client=httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)))
    app.dependency_overrides[dependencies.get_places_service] = lambda: service
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile()  # signed-in callers only
    try:
        res = TestClient(app).post("/places/route", json={"stops": [
            {"latitude": p.lat, "longitude": p.lng} for p in line]})
        assert res.status_code == 200
        body = res.json()
        assert body["distanceMeters"] == 456000 and body["durationText"] == "4h 30m"
        assert body["points"][0] == {"lat": 41.8781, "lng": -87.6298}
    finally:
        app.dependency_overrides.clear()


def test_create_trip_stores_must_visit_places_with_who_added_them():
    client = TestClient(app)
    user = make_profile()
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    mock_db = MagicMock()
    mock_db.collection.return_value.document.return_value.id = "trip-mv"
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "name": "Barcelona",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-17",
            "primaryDestination": "Barcelona, Spain",
            "primaryDestinationPlaceId": "osm_R347950",
            "mustVisit": [{"placeId": "osm_W23762981", "name": "Sagrada Família",
                           "address": "C/ de Mallorca, 401, Barcelona", "location": {"lat": 41.4036, "lng": 2.1744}}],
            "preferences": {"budget": 1000},
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 201, res.text
        stored = mock_batch.set.call_args_list[0].args[1]["mustVisit"]
        entry = stored[0]
        assert {k: v for k, v in entry.items() if k not in ("id", "addedAt")} == {
            "placeId": "osm_W23762981", "name": "Sagrada Família",
            "address": "C/ de Mallorca, 401, Barcelona", "location": {"lat": 41.4036, "lng": 2.1744},
            "types": [], "addedBy": user.uid, "addedByUsername": user.username}
        assert entry["id"] and entry["addedAt"]
        assert res.json()["mustVisit"][0]["addedBy"] == user.uid

        # Who added a place is the caller, whatever the request says.
        spoofed = {**payload, "mustVisit": [{**payload["mustVisit"][0], "addedBy": "someone-else", "addedByUsername": "x"}]}
        assert client.post("/trips", json=spoofed).status_code == 201
        forced = [c.args[1] for c in mock_batch.set.call_args_list if "mustVisit" in c.args[1]][-1]["mustVisit"][0]
        assert forced["addedBy"] == user.uid and forced["addedByUsername"] == user.username

        bad = {**payload, "mustVisit": [{"placeId": "has spaces", "name": "x"}]}
        assert client.post("/trips", json=bad).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_off_path_distance_out_of_range_is_rejected():
    client = TestClient(app)
    user = make_profile(uid="user-pref-2", username="traveler")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: MagicMock()
    base = {
        "name": "Too Far",
        "tripType": "destination",
        "startDate": "2026-08-01",
        "endDate": "2026-08-03",
        "primaryDestination": "Tokyo, Japan",
    }
    try:
        res = client.post("/trips", json={**base, "preferences": {"budget": 1000, "detourKm": 1000}})
        assert res.status_code == 422
        assert "between 0 and 30 km for a destination trip" in res.text
        road = {**base, "tripType": "road_trip", "startingCity": "Dallas, TX", "endingCity": "Durango, CO"}
        res = client.post("/trips", json={**road, "preferences": {"budget": 1000, "detourKm": 51}})
        assert res.status_code == 422
        assert "between 1 and 50 km for a road trip" in res.text
    finally:
        app.dependency_overrides.clear()


def test_create_road_trip_no_available_route_is_422():
    import httpx
    from app.services.places import PlacesService

    client = TestClient(app)
    user = make_profile(uid="user-road-unroutable", username="traveler")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    mock_db = MagicMock()
    app.dependency_overrides[get_db] = lambda: mock_db

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.geoapify.com" and request.url.path == "/v2/place-details":
            osm_id = request.url.params.get("osm_id")
            if osm_id == "207359":
                return httpx.Response(
                    200,
                    json={"features": [{"properties": {"name": "Los Angeles", "lat": 34.0522, "lon": -118.2437}}]},
                )
            return httpx.Response(
                200,
                json={"features": [{"properties": {"name": "Juneau", "lat": 58.3019, "lon": -134.4197}}]},
            )
        if request.url.host == "api.mapbox.com":
            return httpx.Response(200, json={"code": "NoRoute", "routes": []})
        return httpx.Response(400, json={"message": "No route found"})

    service = PlacesService(
        geoapify_key="fake-geo",
        mapbox_token="fake-mapbox",
        client=httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)),
    )
    app.dependency_overrides[dependencies.get_places_service] = lambda: service

    try:
        res = client.post(
            "/trips",
            json={
                "name": "Unroutable Road Trip",
                "tripType": "road_trip",
                "startDate": "2026-08-01",
                "endDate": "2026-08-05",
                "startingCity": "Los Angeles, CA",
                "startingCityPlaceId": "osm_R207359",
                "endingCity": "Juneau, AK",
                "endingCityPlaceId": "osm_R999999",
                "stops": [
                    {"placeId": "osm_R207359", "name": "Los Angeles"},
                    {"placeId": "osm_R999999", "name": "Juneau"},
                ],
                "preferences": {"budget": 2000, "detourKm": 15},
            },
        )
        assert res.status_code == 422
        body = res.json()
        assert body["error"]["code"] == "ROUTE_NOT_DRIVABLE"
        assert "no available routes" in body["error"]["message"].lower()
        mock_db.batch.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_create_destination_trip_invalid_or_unresolvable_location_is_422():
    import httpx
    from app.services.places import PlacesService

    client = TestClient(app)
    user = make_profile(uid="user-dest-invalid", username="traveler")
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    mock_db = MagicMock()
    app.dependency_overrides[get_db] = lambda: mock_db

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        # Return empty features for unknown/invalid location
        return httpx.Response(200, json={"features": []})

    service = PlacesService(
        geoapify_key="fake-geo",
        mapbox_token="fake-mapbox",
        client=httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)),
    )
    app.dependency_overrides[dependencies.get_places_service] = lambda: service

    try:
        # 1. Unresolvable destination place ID / name
        res_unknown = client.post(
            "/trips",
            json={
                "name": "Invalid Destination Trip",
                "tripType": "destination",
                "startDate": "2026-08-01",
                "endDate": "2026-08-05",
                "startingCity": "New York, NY",
                "startingCityPlaceId": "osm_R175905",
                "primaryDestination": "NonexistentAtlantisXYZ",
                "primaryDestinationPlaceId": "osm_R00000000",
                "stops": [{"placeId": "osm_R00000000", "name": "NonexistentAtlantisXYZ"}],
                "preferences": {"budget": 2000},
            },
        )
        assert res_unknown.status_code == 422
        body_unknown = res_unknown.json()
        assert body_unknown["error"]["code"] == "ROUTE_NOT_COMPUTABLE"
        assert "invalid or cannot be reached" in body_unknown["error"]["message"].lower()

        # 2. Same starting city and destination
        res_same = client.post(
            "/trips",
            json={
                "name": "Same Start And Dest",
                "tripType": "destination",
                "startDate": "2026-08-01",
                "endDate": "2026-08-05",
                "startingCity": "Barcelona, Spain",
                "startingCityPlaceId": "osm_R347950",
                "primaryDestination": "Barcelona, Spain",
                "primaryDestinationPlaceId": "osm_R347950",
                "preferences": {"budget": 2000},
            },
        )
        assert res_same.status_code == 422
        assert "same as the starting city" in res_same.text.lower()

        # 3. Custom unverified place ID
        res_custom = client.post(
            "/trips",
            json={
                "name": "Unverified Custom Place",
                "tripType": "destination",
                "startDate": "2026-08-01",
                "endDate": "2026-08-05",
                "primaryDestination": "RandomFreeText",
                "primaryDestinationPlaceId": "custom_RandomFreeText",
                "preferences": {"budget": 2000},
            },
        )
        assert res_custom.status_code == 422
        mock_db.batch.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_validate_road_trip_route():
    import httpx
    from app.services.places import PlacesService

    client = TestClient(app)
    app.dependency_overrides[dependencies.get_places_service] = lambda: _offline_places_service()

    # 1. Single stop or empty stops is valid
    res_single = client.post(
        "/trips/validate-route",
        json={"startingCity": "Los Angeles, CA", "startingCityPlaceId": "osm_R207359"},
    )
    assert res_single.status_code == 200
    assert res_single.json()["valid"] is True

    # 2. Known valid route (LA to SF)
    res_valid = client.post(
        "/trips/validate-route",
        json={
            "startingCity": "Los Angeles, CA",
            "startingCityPlaceId": "osm_R207359",
            "endingCity": "San Francisco, CA",
            "endingCityPlaceId": "osm_R111968",
        },
    )
    assert res_valid.status_code == 200
    assert res_valid.json()["valid"] is True

    # 3. Disjoint region (Honolulu to Los Angeles) returns 422 ROUTE_NOT_DRIVABLE
    res_disjoint = client.post(
        "/trips/validate-route",
        json={
            "startingCity": "Honolulu, HI",
            "endingCity": "Los Angeles, CA",
        },
    )
    assert res_disjoint.status_code == 422
    assert res_disjoint.json()["error"]["code"] == "ROUTE_NOT_DRIVABLE"

    # 4. Disjoint stop along the way (LA -> Honolulu -> SF)
    res_stop_disjoint = client.post(
        "/trips/validate-route",
        json={
            "startingCity": "Los Angeles, CA",
            "endingCity": "San Francisco, CA",
            "stopsAlongWay": ["Honolulu, HI"],
        },
    )
    assert res_stop_disjoint.status_code == 422
    assert res_stop_disjoint.json()["error"]["code"] == "ROUTE_NOT_DRIVABLE"

    # 5. Unroutable coordinates via PlacesService
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.geoapify.com" and request.url.path == "/v2/place-details":
            osm_id = request.url.params.get("osm_id")
            if osm_id == "207359":
                return httpx.Response(
                    200,
                    json={"features": [{"properties": {"name": "Los Angeles", "lat": 34.0522, "lon": -118.2437}}]},
                )
            return httpx.Response(
                200,
                json={"features": [{"properties": {"name": "Juneau", "lat": 58.3019, "lon": -134.4197}}]},
            )
        if request.url.host == "api.mapbox.com":
            return httpx.Response(200, json={"code": "NoRoute", "routes": []})
        return httpx.Response(400, json={"message": "No route found"})

    service = PlacesService(
        geoapify_key="fake-geo",
        mapbox_token="fake-mapbox",
        client=httpx.AsyncClient(transport=httpx.MockTransport(mock_handler)),
    )
    app.dependency_overrides[dependencies.get_places_service] = lambda: service

    try:
        res_unroutable = client.post(
            "/trips/validate-route",
            json={
                "startingCity": "Los Angeles, CA",
                "startingCityPlaceId": "osm_R207359",
                "endingCity": "Juneau, AK",
                "endingCityPlaceId": "osm_R999999",
                "stops": [
                    {"placeId": "osm_R207359", "name": "Los Angeles"},
                    {"placeId": "osm_R999999", "name": "Juneau"},
                ],
            },
        )
        assert res_unroutable.status_code == 422
        assert res_unroutable.json()["error"]["code"] == "ROUTE_NOT_DRIVABLE"
    finally:
        app.dependency_overrides.clear()

    # 6. Additional stop checked against one of start or end destination when both available
    # Start: LA, End: SF (both in _KNOWN_PLACE_COORDS)
    # Stop: Chicago (in _KNOWN_PLACE_COORDS, routable to start)
    app.dependency_overrides[dependencies.get_places_service] = lambda: _offline_places_service()
    res_with_wp = client.post(
        "/trips/validate-route",
        json={
            "startingCity": "Los Angeles, CA",
            "startingCityPlaceId": "osm_R207359",
            "endingCity": "San Francisco, CA",
            "endingCityPlaceId": "osm_R111968",
            "stopsAlongWay": ["Chicago, IL"],
            "stopsAlongWayPlaceIds": ["osm_R122604"],
        },
    )
    assert res_with_wp.status_code == 200
    assert res_with_wp.json()["valid"] is True

    # 7. Washington DC to Philadelphia with Sydney Australia as a stop fails
    res_sydney = client.post(
        "/trips/validate-route",
        json={
            "startingCity": "Washington, DC",
            "endingCity": "Philadelphia, PA",
            "stopsAlongWay": ["Sydney, Australia"],
        },
    )
    assert res_sydney.status_code == 422
    assert res_sydney.json()["error"]["code"] == "ROUTE_NOT_DRIVABLE"
    app.dependency_overrides.clear()


def test_create_road_trip_unroutable_stop_fails():
    client = TestClient(app)
    user = make_profile()
    app.dependency_overrides[dependencies.require_profile] = lambda: user

    mock_db = MagicMock()
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        payload = {
            "name": "DC to Philly via Sydney",
            "tripType": "road_trip",
            "startDate": "2026-07-01",
            "endDate": "2026-07-07",
            "startingCity": "Washington, DC",
            "endingCity": "Philadelphia, PA",
            "stopsAlongWay": ["Sydney, Australia"],
            "preferences": {
                "budget": 3000,
                "pace": "packed",
                "detourKm": 25,
            },
        }
        res = client.post("/trips", json=payload)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "ROUTE_NOT_DRIVABLE"
    finally:
        app.dependency_overrides.clear()







def _workspace_trip(trip_type: str, owner: str) -> TripOut:
    from app.schemas.trips import PlaceItem
    return TripOut(
        id="trip-ws-1",
        name="Workspace Trip",
        trip_type=trip_type,
        start_date=date(2026, 7, 1),
        end_date=date(2026, 7, 3),
        is_round_trip=False,
        round_trip=False,
        visibility="private",
        is_public=False,
        shared_user_ids=[],
        is_shared_on_homepage=False,
        destination_summary="Chicago → Nashville",
        stops=[PlaceItem(place_id="place-chicago", name="Chicago, IL"),
               PlaceItem(place_id="place-nashville", name="Nashville, TN")],
        preferences=TripPreferencesOut(budget=1200, pace="moderate"),
        trip_members={owner: TripMember(role="owner", joined_at=datetime.now(timezone.utc))},
        created_at=datetime.now(timezone.utc),
        updated_at=datetime.now(timezone.utc),
    )


def test_trip_workspace_has_the_trip_plan_and_route_in_one_response(monkeypatch):
    from app.schemas.places import TripRouteResult
    from recommendation_system.schemas import TripPlanResponse

    owner = make_profile(uid="ws-owner")
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: _workspace_trip("road_trip", owner.uid))

    async def plan(db, trip_id, **kwargs):
        return TripPlanResponse(trip_id=trip_id, status="complete")

    async def route(db, caller, trip_id, places_service, trip=None):
        assert trip is not None  # the trip already read is passed on, not read again
        return TripRouteResult(trip_id=trip_id, distance_meters=760000, duration_seconds=25200,
                               duration_text="7h", distance_text="472.2 mi", points=[{"lat": 41.9, "lng": -87.6}])

    monkeypatch.setattr("recommendation_system.api.service.get_plan_for_trip", plan)
    monkeypatch.setattr("app.services.trips.get_trip_route", route)
    try:
        res = TestClient(app).get("/trips/trip-ws-1/workspace")
        assert res.status_code == 200, res.text
        body = res.json()
        assert body["trip"]["id"] == "trip-ws-1" and body["plan"]["status"] == "complete"
        assert body["route"]["distanceText"] == "472.2 mi"
    finally:
        app.dependency_overrides.clear()


def test_trip_workspace_without_a_route_still_answers(monkeypatch):
    from recommendation_system.schemas import TripPlanResponse

    owner = make_profile(uid="ws-owner")
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: _workspace_trip("road_trip", owner.uid))

    async def plan(db, trip_id, **kwargs):
        return TripPlanResponse(trip_id=trip_id, status="complete")

    async def no_route(*args, **kwargs):
        from app.errors import RouteNotDrivable
        raise RouteNotDrivable()

    monkeypatch.setattr("recommendation_system.api.service.get_plan_for_trip", plan)
    monkeypatch.setattr("app.services.trips.get_trip_route", no_route)
    try:
        res = TestClient(app).get("/trips/trip-ws-1/workspace")
        assert res.status_code == 200 and res.json()["route"] is None
    finally:
        app.dependency_overrides.clear()


def test_trip_workspace_of_someone_elses_private_trip_is_403(monkeypatch):
    from recommendation_system.schemas import TripPlanResponse

    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile(uid="stranger")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: _workspace_trip("destination", "ws-owner"))

    async def plan(db, trip_id, **kwargs):
        return TripPlanResponse(trip_id=trip_id, status="complete")

    monkeypatch.setattr("recommendation_system.api.service.get_plan_for_trip", plan)
    try:
        res = TestClient(app).get("/trips/trip-ws-1/workspace")
        assert res.status_code == 403
    finally:
        app.dependency_overrides.clear()


def test_owner_renames_the_trip(monkeypatch):
    owner = make_profile(uid="ws-owner")
    renamed: dict[str, str] = {}
    app.dependency_overrides[dependencies.require_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: _workspace_trip("destination", owner.uid))

    def set_name(db, trip_id, name, expected_version, updated_by):
        renamed[trip_id] = name
        return _workspace_trip("destination", owner.uid).model_copy(update={"name": name})

    monkeypatch.setattr("app.repositories.trips.set_name", set_name)
    try:
        res = TestClient(app).put("/trips/trip-ws-1/name?expectedVersion=0", json={"name": "  Summer in Barcelona  "})
        assert res.status_code == 200, res.text
        assert res.json()["name"] == "Summer in Barcelona" and renamed == {"trip-ws-1": "Summer in Barcelona"}
    finally:
        app.dependency_overrides.clear()


def test_only_owners_and_editors_rename_and_names_cant_be_blank(monkeypatch):
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="stranger")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: _workspace_trip("destination", "ws-owner"))
    try:
        client = TestClient(app)
        res = client.put("/trips/trip-ws-1/name?expectedVersion=0", json={"name": "Mine now"})
        assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"
        # Access is checked before the body, so a stranger learns nothing about what would be accepted.
        assert client.put("/trips/trip-ws-1/name?expectedVersion=0", json={"name": "   "}).status_code == 403

        app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="ws-owner")
        assert client.put("/trips/trip-ws-1/name?expectedVersion=0", json={"name": "   "}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_set_excluded_locations_endpoint(monkeypatch):
    owner = make_profile(uid="ws-owner")
    app.dependency_overrides[dependencies.require_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()
    saved: list = []

    def fake_get_trip(db, tid):
        return _workspace_trip("destination", owner.uid).model_copy(
            update={"excluded_locations": saved}
        )

    def fake_set_excluded(db, trip_id, places, expected_version, updated_by):
        nonlocal saved
        saved = places
        return _workspace_trip("destination", owner.uid).model_copy(
            update={"excluded_locations": places}
        )

    monkeypatch.setattr("app.repositories.trips.get_trip", fake_get_trip)
    monkeypatch.setattr("app.repositories.trips.set_excluded_locations", fake_set_excluded)

    try:
        client = TestClient(app)
        payload = {
            "excludedLocations": [
                {"placeId": "osm_R12345", "name": "Versailles", "description": "Versailles, France"}
            ]
        }
        res = client.put("/trips/trip-ws-1/excluded-locations?expectedVersion=0", json=payload)
        assert res.status_code == 200, res.text
        data = res.json()
        assert len(data["excludedLocations"]) == 1
        assert data["excludedLocations"][0]["placeId"] == "osm_R12345"
        assert data["excludedLocations"][0]["name"] == "Versailles"
    finally:
        app.dependency_overrides.clear()



def _trip_doc(owner_uid: str, *, is_public: bool = False, extra_members: dict | None = None) -> MagicMock:
    members = {
        owner_uid: {"role": "owner", "joinedAt": datetime.now(timezone.utc).isoformat()},
        **(extra_members or {}),
    }
    doc = MagicMock()
    doc.exists = True
    doc.to_dict.return_value = {
        "id": "trip-1",
        "name": "Shared Trip",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-10",
        "isRoundTrip": False,
        "visibility": "public" if is_public else "private",
        "isPublic": is_public,
        "destinationSummary": "Paris, France",
        "preferences": {"budget": 1000},
        "tripMembers": members,
        "createdAt": datetime.now(timezone.utc),
        "updatedAt": datetime.now(timezone.utc),
    }
    return doc


def test_set_visibility_as_owner_makes_trip_public():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="owner-1")
    mock_db = MagicMock()
    doc_ref = mock_db.collection.return_value.document.return_value
    doc_ref.get.side_effect = [_trip_doc("owner-1"), _trip_doc("owner-1", is_public=True)]
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.put("/trips/trip-1/visibility", json={"isPublic": True})
        assert res.status_code == 200
        assert res.json()["isPublic"] is True
        written = doc_ref.update.call_args.args[0]
        assert written["isPublic"] is True
        assert written["visibility"] == "public"
    finally:
        app.dependency_overrides.clear()


def test_set_visibility_as_editor_forbidden():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="editor-1")
    mock_db = MagicMock()
    doc_ref = mock_db.collection.return_value.document.return_value
    doc_ref.get.return_value = _trip_doc(
        "owner-1", extra_members={"editor-1": {"role": "editor", "joinedAt": datetime.now(timezone.utc).isoformat()}})
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.put("/trips/trip-1/visibility", json={"isPublic": True})
        assert res.status_code == 403
        doc_ref.update.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_set_visibility_without_token_is_401():
    client = TestClient(app)
    res = client.put("/trips/trip-1/visibility", json={"isPublic": True})
    assert res.status_code == 401


def test_get_public_trip_as_guest_success():
    client = TestClient(app)
    mock_db = MagicMock()
    mock_db.collection.return_value.document.return_value.get.return_value = _trip_doc("owner-1", is_public=True)
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/trips/trip-1")  # no token: optional_profile falls back to the guest profile
        assert res.status_code == 200
        assert res.json()["isPublic"] is True
    finally:
        app.dependency_overrides.clear()


def test_set_visibility_lists_and_private_unlists():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="owner-1")
    mock_db = MagicMock()
    doc_ref = mock_db.collection.return_value.document.return_value
    doc_ref.get.return_value = _trip_doc("owner-1", is_public=True)
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.put("/trips/trip-1/visibility", json={"isPublic": True, "isListed": True})
        assert res.status_code == 200
        assert doc_ref.update.call_args.args[0]["isSharedOnHomepage"] is True

        res = client.put("/trips/trip-1/visibility", json={"isPublic": False})
        assert res.status_code == 200
        assert doc_ref.update.call_args.args[0]["isSharedOnHomepage"] is False

        res = client.put("/trips/trip-1/visibility", json={"isPublic": True})  # listing left as it was
        assert "isSharedOnHomepage" not in doc_ref.update.call_args.args[0]
    finally:
        app.dependency_overrides.clear()


def test_set_visibility_listed_but_private_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="owner-1")
    app.dependency_overrides[get_db] = lambda: MagicMock()
    try:
        res = client.put("/trips/trip-1/visibility", json={"isPublic": False, "isListed": True})
        assert res.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_browse_trips_as_guest_hides_member_details():
    client = TestClient(app)
    older = _trip_doc("owner-1", is_public=True)
    older.id = "trip-old"
    older.to_dict.return_value["updatedAt"] = datetime(2026, 1, 1, tzinfo=timezone.utc)
    newer = _trip_doc("owner-2", is_public=True)
    newer.id = "trip-new"
    newer.to_dict.return_value["tripMembers"]["owner-2"].update({"username": "zeke", "email": "zeke@example.com"})
    mock_db = MagicMock()
    ordered = mock_db.collection.return_value.where.return_value.where.return_value.order_by.return_value
    # Firestore sorts, cuts and (select) reads only what a card needs, newest first
    ordered.limit.return_value.select.return_value.stream.return_value = [newer, older]
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.get("/trips/browse")  # no token
        assert res.status_code == 200
        # Read from the shared listing (the newest SUGGEST_SCAN, kept a few minutes for every request), so reads
        # don't grow with the number of listed trips or of visits.
        mock_db.collection.return_value.where.return_value.where.return_value.order_by.assert_called_once()
        assert mock_db.collection.return_value.where.return_value.where.return_value.order_by.call_args.args == ("updatedAt",)
        from app.services.browse import SUGGEST_SCAN
        ordered.limit.assert_called_once_with(SUGGEST_SCAN)
        data = res.json()
        assert [t["id"] for t in data] == ["trip-new", "trip-old"]
        assert data[0]["ownerUsername"] == "zeke"
        assert "zeke@example.com" not in res.text
        assert "tripMembers" not in data[0] and "preferences" not in data[0]
    finally:
        app.dependency_overrides.clear()


def test_a_round_trips_route_goes_through_the_return_stop_and_back_to_the_start(monkeypatch):
    import httpx
    from app.services.places import PlacesService
    from app.schemas.trips import PlaceItem

    client = TestClient(app)
    owner = make_profile(uid="route-owner-2")
    app.dependency_overrides[dependencies.optional_profile] = lambda: owner
    app.dependency_overrides[get_db] = lambda: MagicMock()

    mock_trip = MagicMock()
    mock_trip.id = "trip-route-002"
    mock_trip.trip_type = "road_trip"
    mock_trip.round_trip = True
    mock_trip.is_round_trip = True
    mock_trip.visibility = "private"
    mock_trip.is_public = False
    mock_trip.shared_user_ids = []
    mock_trip.stops = [PlaceItem(place_id="dal", name="Dallas"), PlaceItem(place_id="dur", name="Durango")]
    mock_trip.trip_members = {owner.uid: MagicMock(role="owner")}
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, tid: mock_trip)
    # the plan: Dallas, Durango, and the city the way home goes through, driven 0 -> 1 -> 2 -> 0
    plan_stops = [
        {"name": "Dallas", "placeId": "dal", "location": {"lat": 32.7767, "lng": -96.797}},
        {"name": "Durango", "placeId": "dur", "location": {"lat": 37.2753, "lng": -107.8801}},
        {"name": "Albuquerque", "placeId": "abq", "location": {"lat": 35.0844, "lng": -106.6504}},
    ]
    monkeypatch.setattr("recommendation_system.storage.repository.load_latest", lambda db, tid: {
        "status": "complete", "stops": plan_stops, "routeOrder": {"order": [0, 1, 2, 0], "spots": [1, 2]}})

    seen = {}

    async def handler(request: httpx.Request) -> httpx.Response:
        seen["path"] = request.url.path
        return httpx.Response(200, json={"code": "Ok", "routes": [{
            "geometry": "_izlhA~rlgdF_{geC~ywl@_kwzCn`{nI",
            "legs": [{"distance": 1, "duration": 1}] * 3}]})

    service = PlacesService(geoapify_key="g", mapbox_token="m",
                            client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    app.dependency_overrides[dependencies.get_places_service] = lambda: service
    try:
        res = client.get("/trips/trip-route-002/route")
        assert res.status_code == 200
        coords = seen["path"].rsplit("/", 1)[-1].split(";")
        assert len(coords) == 4  # Dallas, Durango, Albuquerque, and back to Dallas: it finishes at the start
        assert coords[0] == coords[-1] and coords[1] != coords[2]
        assert [s["name"] for s in res.json()["stops"]] == ["Dallas", "Durango", "Albuquerque", "Dallas"]
    finally:
        app.dependency_overrides.clear()


def test_a_road_trip_across_great_britain_passes_the_name_check():
    """Glasgow to London was refused: ", Scotland" read as ", SC" (South Carolina), so the two ends looked to be on
    different continents before any routing was asked."""
    from app.errors import RouteNotDrivable
    from app.services.trips import _check_names_drivable

    _check_names_drivable(["Glasgow, Scotland, United Kingdom", "London, England, United Kingdom"])
    _check_names_drivable(["Cardiff, Wales, United Kingdom", "Notting Hill, London", "Edinburgh, Scotland"])
    _check_names_drivable(["Barcelona, Catalonia, Spain", "Paris, France"])
    with pytest.raises(RouteNotDrivable):
        _check_names_drivable(["Glasgow, Scotland, United Kingdom", "Boston, MA"])


@pytest.mark.parametrize(("name", "region"), [
    ("Glasgow, Scotland, United Kingdom", "eurasia"),
    ("Cardiff, Wales, United Kingdom", "eurasia"),
    ("Notting Hill, London", "eurasia"),
    ("Barcelona, Catalonia, Spain", "eurasia"),
    ("Washington, Tyne and Wear, United Kingdom", "eurasia"),
    ("Paris, TX", "north_america"),
    ("Seattle, WA", "north_america"),
    ("Honolulu, HI", "hawaii"),
    ("Prague, Czechia", None),
])
def test_place_names_only_count_whole_words_toward_a_region(name, region):
    from app.services.trips import _region_bucket

    assert _region_bucket(name) == region


def test_a_stop_found_by_name_takes_the_match_near_the_trips_other_stops():
    """When Geoapify can't look a stop up by its id (rate-limited while a new trip's other lookups run), the stop is
    found by its name. "Glasgow" first matches Glasgow, Kentucky: the route lookup took it and refused Glasgow to
    London as an ocean crossing (GET /trips/{id}/route, 422)."""
    import asyncio

    from app.schemas.places import PlaceSearchResult
    from app.schemas.trips import PlaceItem
    from app.services.trips import _check_coordinates_drivable, _resolve_trip_stops

    class IdLookupDown:
        _client = None

        def is_configured(self) -> bool:
            return True

        async def get_place_location(self, place_id: str):
            return (51.5074, -0.1278) if place_id == "london-id" else None  # Glasgow's lookup failed

        async def search_places(self, query: str):
            assert query == "Glasgow"
            return [
                PlaceSearchResult(id="ky", name="Glasgow", latitude=36.9959, longitude=-85.9125),
                PlaceSearchResult(id="sct", name="Glasgow", latitude=55.8612, longitude=-4.2502),
            ]

    coords, items = asyncio.run(_resolve_trip_stops(
        [PlaceItem(place_id="glasgow-id", name="Glasgow"), PlaceItem(place_id="london-id", name="London")],
        IdLookupDown(),
    ))
    assert coords == [(55.8612, -4.2502), (51.5074, -0.1278)]
    _check_coordinates_drivable(coords)  # no ocean in the way


@pytest.mark.parametrize(("budget", "band"), [(None, None), (0, None), (400, "budget"), (999, "budget"),
                                              (1000, "moderate"), (2999, "moderate"), (3000, "premium")])
def test_a_listed_trip_shows_its_whole_budget_as_a_band(budget, band):
    """The trip's total per traveler: under $1,000 is budget, under $3,000 moderate, the rest premium, however long the
    trip. The amount itself stays private."""
    from datetime import date

    from app.services.trips import budget_band

    assert budget_band(budget, date(2026, 6, 1), date(2026, 6, 5)) == band
    assert budget_band(budget, date(2026, 6, 1), date(2026, 6, 28)) == band  # a longer trip: the same band


@pytest.mark.parametrize(("cost", "budget", "band"), [
    (800, 2500, "budget"),      # shown at $800: under $1,000, whatever its owner set aside
    (1500, 600, "moderate"),    # shown at $1,500: not under $1,000
    (None, 2500, "moderate"),   # no price yet: its owner's budget, as before
    (0, 400, "budget"),         # a plan without costs is no price
    (None, None, None),
])
def test_a_listed_trips_band_follows_the_price_its_card_shows(cost, budget, band):
    """Browse Trips' budget filter puts a trip in the band of the price on its card, not of its owner's budget."""
    from datetime import date

    from app.services.trips import listed_budget_band

    assert listed_budget_band(cost, budget, date(2026, 6, 1), date(2026, 6, 5)) == band


def test_a_browse_index_entry_saved_with_its_old_band_is_read_in_the_band_of_its_price(monkeypatch):
    """Cards indexed before the band followed the price come back in the right band, without rebuilding the index."""
    from app.services import browse, browse_index
    from app.services.browse import Filters, matches

    entry = {
        "id": "t1", "name": "Cheap Lisbon", "tripType": "destination", "startDate": "2026-06-01",
        "endDate": "2026-06-05", "destinationSummary": "Lisbon, Portugal", "pace": "moderate", "styles": [],
        "costUsd": 800, "budgetBand": "moderate", "updatedAt": "2026-05-01T00:00:00Z", "budget": 2500,
    }
    monkeypatch.setattr(browse_index, "read_entries", lambda db: [entry])
    [listed] = browse._read_listing(object())
    assert listed.out.budget_band == "budget"
    assert matches(listed.out, "all", Filters(budget="budget"))
    assert not matches(listed.out, "all", Filters(budget="moderate"))


def test_the_owner_writes_a_trips_description_tidied_and_blank_clears_it():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="owner-1")
    mock_db = MagicMock()
    doc_ref = mock_db.collection.return_value.document.return_value
    doc_ref.get.return_value = _trip_doc("owner-1")
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.put("/trips/trip-1/description", json={"description": "  Five days of\n tapas and tiles. "})
        assert res.status_code == 200
        assert doc_ref.update.call_args.args[0]["description"] == "Five days of tapas and tiles."
        client.put("/trips/trip-1/description", json={"description": "   "})
        assert doc_ref.update.call_args.args[0]["description"] is None
        too_long = client.put("/trips/trip-1/description", json={"description": "x" * 501})
        assert too_long.status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_only_the_owner_writes_a_trips_description():
    client = TestClient(app)
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid="editor-1")
    mock_db = MagicMock()
    doc_ref = mock_db.collection.return_value.document.return_value
    doc_ref.get.return_value = _trip_doc(
        "owner-1", extra_members={"editor-1": {"role": "editor", "joinedAt": datetime.now(timezone.utc).isoformat()}})
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.put("/trips/trip-1/description", json={"description": "Mine now"})
        assert res.status_code == 403
        doc_ref.update.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_lists_of_trips_read_only_what_a_card_needs():
    """A trip document carries its stored flight and hotel options (often hundreds of KB): lists leave them out."""
    from app.repositories import trips as trips_repo

    db = MagicMock()
    query = db.collection.return_value.where.return_value.where.return_value.order_by.return_value
    query.limit.return_value.select.return_value.stream.return_value = []
    trips_repo.list_browse_trips_after(db, None, 40)
    selected = set(query.limit.return_value.select.call_args.args[0])
    assert {"name", "preferences", "tripMembers", "imageUrl", "derivedStyles"} <= selected
    assert not {"flightRoute", "hotelOptions", "stayHotels", "sideTripFlights"} & selected


@pytest.mark.parametrize(("viewer", "searched"), [("ws-owner", True), ("stranger", False)])
def test_a_trip_without_hotels_gets_its_first_options_only_for_its_members(monkeypatch, viewer, searched):
    """A visitor opening a public trip doesn't set off a live hotel search, or write hotels into someone else's
    trip; the owner's first visit looks for them alongside reading the plan."""
    from app.rate_limit import limit_places_optional
    from app.schemas.hotels import HotelSearchResponse
    from recommendation_system.schemas import TripPlanResponse

    trip = _workspace_trip("destination", "ws-owner").model_copy(update={
        "visibility": "public", "is_public": True, "primary_destination": "Lisbon"})
    db = MagicMock()
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile(uid=viewer)
    app.dependency_overrides[limit_places_optional] = lambda: make_profile(uid=viewer)
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda _db, _tid: trip)

    async def plan(db, trip_id, **kwargs):
        return TripPlanResponse(trip_id=trip_id, status="complete")

    calls: list[str] = []

    async def hotels(**kwargs):
        calls.append(kwargs["destination"])
        return HotelSearchResponse(has_hotels=False)

    monkeypatch.setattr("recommendation_system.api.service.get_plan_for_trip", plan)
    monkeypatch.setattr("app.routers.trips.search_destination_hotels", hotels)
    try:
        assert TestClient(app).get("/trips/trip-ws-1/workspace").status_code == 200
        assert calls == (["Lisbon"] if searched else [])
    finally:
        app.dependency_overrides.clear()


def test_the_workspace_doesnt_wait_on_a_slow_first_hotel_search(monkeypatch):
    """The trip and its plan come back once the hotel budget is up; the search goes on (the page asks for its hotels
    itself, and joins it). One that answers within the budget still comes with the workspace."""
    import asyncio
    import time

    from app.rate_limit import limit_places_optional
    from app.schemas.hotels import HotelOption, HotelSearchResponse
    from recommendation_system.schemas import TripPlanResponse

    trip = _workspace_trip("destination", "ws-owner").model_copy(update={"primary_destination": "Lisbon"})
    db = MagicMock()
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile(uid="ws-owner")
    app.dependency_overrides[limit_places_optional] = lambda: make_profile(uid="ws-owner")
    app.dependency_overrides[get_db] = lambda: db
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda _db, _tid: trip)
    monkeypatch.setattr("app.routers.trips.WORKSPACE_HOTELS_BUDGET_S", 0.05)

    async def plan(db, trip_id, **kwargs):
        return TripPlanResponse(trip_id=trip_id, status="complete")

    delay = {"s": 2.0}
    found = HotelSearchResponse(has_hotels=True, options=[HotelOption(
        id="h1", name="Hotel Lisboa", price_per_night_usd=100.0, total_price_usd=300.0)])

    async def hotels(**kwargs):
        await asyncio.sleep(delay["s"])
        return found

    monkeypatch.setattr("recommendation_system.api.service.get_plan_for_trip", plan)
    monkeypatch.setattr("app.routers.trips.search_destination_hotels", hotels)
    try:
        started = time.monotonic()
        slow = TestClient(app).get("/trips/trip-ws-1/workspace")
        assert slow.status_code == 200 and time.monotonic() - started < 1.5
        assert not (slow.json()["trip"].get("hotelOptions") or {}).get("hasHotels")

        delay["s"] = 0.0
        quick = TestClient(app).get("/trips/trip-ws-1/workspace")
        assert quick.json()["trip"]["hotelOptions"]["options"][0]["name"] == "Hotel Lisboa"
    finally:
        app.dependency_overrides.clear()
