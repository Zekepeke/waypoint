"""What someone who isn't on a trip sees of it (app/services/shared_view.py): no dates (Day 1, Day 2...), and generic
"Hotel" / "Flight" in place of the real ones, priced as they are."""

from datetime import date, datetime, timezone
from unittest.mock import MagicMock

from fastapi.testclient import TestClient

from app import dependencies
from app.dependencies import get_db
from app.main import app
from app.schemas.trips import TripOut
from app.services import shared_view
from app.tests.test_trips_api import _trip_doc, make_profile

HOTEL = {
    "id": "booking-123", "name": "Hôtel Le Marais", "propertyType": "boutique", "starRating": 4, "reviewScore": 9.1,
    "pricePerNightUsd": 210.0, "totalPriceUsd": 1890.0, "photoUrl": "https://img/x.jpg",
    "bookingUrl": "https://booking.com/le-marais", "tier": "recommended", "amenities": ["wifi"],
    "location": {"latitude": 48.857, "longitude": 2.359, "address": "12 Rue de Rivoli"},
}
AIRPORT_ORD = {"iata": "ORD", "name": "O'Hare", "latitude": 41.97, "longitude": -87.9}
AIRPORT_CDG = {"iata": "CDG", "name": "Charles de Gaulle", "latitude": 49.0, "longitude": 2.55}
FLIGHT = {
    "id": "duffel-off-1", "originAirport": AIRPORT_ORD, "destinationAirport": AIRPORT_CDG, "airline": "United Airlines",
    "flightNumber": "UA987", "priceUsd": 750.0, "durationText": "8h 10m", "stops": 0,
    "bookingUrl": "https://book/1", "provider": "duffel",
    "segments": [{"origin": AIRPORT_ORD, "destination": AIRPORT_CDG, "airline": "United Airlines",
                  "flightNumber": "UA987", "departingAt": "2026-06-01T17:45:00", "arrivingAt": "2026-06-02T08:55:00",
                  "duration": "8h 10m"}],
}


def _trip(**extra) -> TripOut:
    doc = _trip_doc("owner-1", is_public=True).to_dict.return_value
    return TripOut.model_validate({
        **doc,
        "hotelOptions": {"hasHotels": True, "checkInDate": "2026-06-01", "checkOutDate": "2026-06-10", "nights": 9,
                         "hotel": HOTEL, "options": [HOTEL]},
        "flightRoute": {"hasFlight": True, "flight": FLIGHT, "options": [FLIGHT], "preferredMatch": "United Airlines"},
        **extra,
    })


def test_a_visitor_sees_the_trip_from_day_one_without_its_dates():
    trip = _trip()
    seen = shared_view.for_visitor(trip, trip)
    assert seen.details_hidden is True
    assert (seen.start_date, seen.end_date) == (shared_view.ANCHOR, date(2000, 1, 12))  # still ten days
    assert seen.hotel_options.check_in_date == "2000-01-03"
    assert seen.created_at == trip.created_at  # when it was made isn't when it happens


def test_a_visitor_sees_a_generic_hotel_and_flight_priced_as_the_real_ones():
    trip = _trip()
    seen = shared_view.for_visitor(trip, trip)
    hotel = seen.hotel_options.hotel
    assert hotel.name == "Hotel"
    assert (hotel.price_per_night_usd, hotel.total_price_usd) == (210.0, 1890.0)
    assert hotel.booking_url is None and hotel.photo_url is None and hotel.location is None
    assert hotel.star_rating is None and hotel.review_score is None
    assert hotel.id == seen.hotel_options.options[0].id != "booking-123"  # the chosen one still lines up

    flight = seen.flight_route.flight
    assert flight.airline == "Flight" and flight.flight_number == ""
    assert flight.price_usd == 750.0
    assert flight.segments == [] and flight.booking_url is None
    assert seen.flight_route.preferred_match is None
    assert "United" not in seen.model_dump_json() and "Marais" not in seen.model_dump_json()
    assert "2026-06" not in seen.model_dump_json(exclude={"created_at", "updated_at"})


def _get_trip_as(uid: str | None):
    db = MagicMock()
    snap = MagicMock(exists=True)
    raw = _trip().model_dump(by_alias=True, mode="json")
    snap.to_dict.return_value = raw
    db.collection.return_value.document.return_value.get.return_value = snap
    app.dependency_overrides[get_db] = lambda: db
    if uid:
        app.dependency_overrides[dependencies.optional_profile] = lambda: make_profile(uid=uid)
    try:
        return TestClient(app).get("/trips/trip-1").json()
    finally:
        app.dependency_overrides.clear()


def test_the_trip_endpoint_hides_details_from_visitors_only():
    stranger = _get_trip_as(None)
    assert stranger["detailsHidden"] is True
    assert stranger["startDate"] == "2000-01-03"
    assert stranger["hotelOptions"]["hotel"]["name"] == "Hotel"

    owner = _get_trip_as("owner-1")
    assert owner["detailsHidden"] is False
    assert owner["startDate"] == "2026-06-01"
    assert owner["flightRoute"]["flight"]["airline"] == "United Airlines"


def test_a_signed_in_stranger_is_a_visitor_too():
    assert _get_trip_as("someone-else")["detailsHidden"] is True


def test_browse_listings_give_a_trips_length_but_not_its_dates(monkeypatch):
    from app.services import trips as trips_service

    trip = _trip()
    monkeypatch.setattr(trips_service.trips_repo, "list_browse_trips_after", lambda _db, _after, _limit: [trip])
    listed = trips_service.list_browse_trips(MagicMock(), 10)[0]
    assert listed.start_date == shared_view.ANCHOR
    assert (listed.end_date - listed.start_date).days == 9  # ten days, as the trip
