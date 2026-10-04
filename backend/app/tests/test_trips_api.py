from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.firebase import get_db
from app.main import app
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


def test_post_trip_without_token_creates_as_guest():
    client = TestClient(app)
    mock_db = MagicMock()
    mock_trip_ref = MagicMock()
    mock_trip_ref.id = "trip-guest-001"
    mock_db.collection.return_value.document.return_value = mock_trip_ref
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch

    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.post("/trips", json={
            "name": "Summer in Spain",
            "tripType": "destination",
            "startDate": "2026-06-15",
            "endDate": "2026-06-22",
            "primaryDestination": "Barcelona, Spain",
            "preferences": {"budget": 3000},
        })
        assert res.status_code == 201
        data = res.json()
        assert "ownerId" not in data
        assert "ownerUsername" not in data
        assert "guest" in data["tripMembers"]
        guest_member = data["tripMembers"]["guest"]
        assert guest_member["role"] == "owner"
        assert guest_member["sharingLocation"] is False
        assert guest_member["lastLatitude"] is None
        assert guest_member["lastLongitude"] is None
        assert "joinedAt" in guest_member
    finally:
        app.dependency_overrides.clear()


def test_missing_budget_is_422():
    client = TestClient(app)
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile()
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
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile()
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
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile()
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
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile()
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
    app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile()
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
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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


def test_create_road_trip_success():
    client = TestClient(app)
    user = make_profile()
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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
    mock_batch = MagicMock()
    mock_db.batch.return_value = mock_batch
    app.dependency_overrides[get_db] = lambda: mock_db
    try:
        res = client.delete("/trips/trip-del-1")
        assert res.status_code == 204
        mock_batch.commit.assert_called_once()
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_as_non_member_forbidden():
    client = TestClient(app)
    user = make_profile(uid="intruder")
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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
    finally:
        app.dependency_overrides.clear()


def test_delete_trip_not_found():
    client = TestClient(app)
    user = make_profile(uid="user-1")
    app.dependency_overrides[dependencies.optional_profile] = lambda: user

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