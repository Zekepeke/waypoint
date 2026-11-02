from __future__ import annotations

import pytest
from unittest.mock import AsyncMock, MagicMock, patch

from app.config import Settings
from app.schemas.hotels import HotelOption, HotelSearchResponse, HotelSelectRequest
from app.services.hotels.booking_client import BookingComClient
from app.services.hotels.fallback_provider import OsmHotelFallbackProvider
from app.services.hotels.service import HotelService


@pytest.fixture
def mock_settings():
    return Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
        enable_booking_api=False,
        rapidapi_booking_key="test-key",
        rapidapi_booking_host="booking-com15.p.rapidapi.com",
    )


@pytest.mark.anyio
async def test_booking_client_parsing():
    client = BookingComClient(api_key="mock_key", host="booking-com15.p.rapidapi.com")
    assert client.is_configured() is True

    raw_hotel = {
        "property": {
            "id": "12345",
            "name": "The Plaza Grand Hotel",
            "latitude": 40.7645,
            "longitude": -73.9744,
            "starRating": 5,
            "reviewScore": 9.2,
            "reviewCount": 1250,
            "photoUrls": ["https://example.com/photo.jpg"],
            "priceBreakdown": {
                "grossPrice": {
                    "value": 450.00,
                    "currency": "USD",
                }
            },
            "amenities": ["Free WiFi", "Spa", "Pool"],
        }
    }

    opt = client._extract_hotel_option(
        raw_hotel,
        nights=2,
        destination="New York",
        check_in="2026-11-01",
        check_out="2026-11-03",
        adults=2,
    )

    assert opt is not None
    assert opt.id == "12345"
    assert opt.name == "The Plaza Grand Hotel"
    assert opt.star_rating == 5.0
    assert opt.review_score == 9.2
    assert opt.total_price_usd == 450.00
    assert opt.price_per_night_usd == 225.00
    assert opt.tier == "luxury"  # 5 stars
    assert opt.photo_url == "https://example.com/photo.jpg"
    assert "booking.com" in opt.booking_url
    assert opt.provider == "booking.com"
    assert opt.is_benchmark_price is False


@pytest.mark.anyio
async def test_osm_fallback_provider():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Seattle",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
    )

    assert resp.has_hotels is True
    assert resp.destination == "Seattle"
    assert resp.nights == 3
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True
    assert len(resp.options) >= 3
    assert resp.hotel is not None
    assert resp.hotel.total_price_usd == round(resp.hotel.price_per_night_usd * 3, 2)
    assert resp.hotel.is_benchmark_price is True
    assert len(resp.budget_options) > 0
    assert len(resp.recommended_options) > 0
    assert len(resp.luxury_options) > 0


@pytest.mark.anyio
async def test_hotel_service_toggle_off(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "false")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )
    # When enable_booking_api is False, BookingComClient should NOT be queried
    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True
    mock_booking_client.search_hotels = AsyncMock()

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    assert service.is_booking_api_enabled() is False

    resp = await service.search_hotels(
        destination="Denver",
        check_in_date="2026-12-01",
        check_out_date="2026-12-04",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_not_called()
    assert resp.has_hotels is True
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True
    assert "ENABLE_BOOKING_API=false" in (resp.fallback_reason or "")


@pytest.mark.anyio
async def test_hotel_service_toggle_on_success(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "true")
    monkeypatch.setenv("RAPIDAPI_BOOKING_KEY", "valid-key")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )

    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True

    fake_hotel = HotelOption(
        id="book_123",
        name="Booking.com Premier Resort",
        price_per_night_usd=195.0,
        total_price_usd=390.0,
        tier="recommended",
        provider="booking.com",
    )
    fake_resp = HotelSearchResponse(
        has_hotels=True,
        destination="Miami",
        nights=2,
        hotel=fake_hotel,
        options=[fake_hotel],
        provider="booking.com",
        is_fallback=False,
    )
    mock_booking_client.search_hotels = AsyncMock(return_value=fake_resp)

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    assert service.is_booking_api_enabled() is True

    resp = await service.search_hotels(
        destination="Miami",
        check_in_date="2026-12-10",
        check_out_date="2026-12-12",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_called_once()
    assert resp.has_hotels is True
    assert resp.provider == "booking.com"
    assert resp.is_fallback is False
    assert resp.hotel.name == "Booking.com Premier Resort"


@pytest.mark.anyio
async def test_hotel_service_toggle_on_fallback_on_error(monkeypatch):
    monkeypatch.setenv("ENABLE_BOOKING_API", "true")
    monkeypatch.setenv("RAPIDAPI_BOOKING_KEY", "valid-key")
    settings = Settings(
        google_application_credentials="dummy.json",
        firebase_project_id="test-project",
    )

    mock_booking_client = MagicMock(spec=BookingComClient)
    mock_booking_client.is_configured.return_value = True
    # Simulate API failure / exception
    mock_booking_client.search_hotels = AsyncMock(side_effect=Exception("RapidAPI 503 Service Unavailable"))

    service = HotelService(
        settings=settings,
        booking_client=mock_booking_client,
    )

    resp = await service.search_hotels(
        destination="Boston",
        check_in_date="2026-12-10",
        check_out_date="2026-12-12",
        use_cache=False,
    )

    mock_booking_client.search_hotels.assert_called_once()
    assert resp.has_hotels is True
    assert resp.provider == "osm_benchmark"
    assert resp.is_fallback is True


@pytest.mark.anyio
async def test_osm_fallback_accommodations_inclusion():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Austin",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
        accommodations=["Motel"],
    )

    assert resp.has_hotels is True
    assert resp.hotel is not None
    assert resp.hotel.property_type == "motel"
    assert any(o.property_type == "motel" for o in resp.options)


@pytest.mark.anyio
async def test_osm_fallback_accommodations_exclusion():
    provider = OsmHotelFallbackProvider()
    resp = await provider.search_hotels(
        destination="Austin",
        check_in_date="2026-11-10",
        check_out_date="2026-11-13",
        adults=2,
        excluded_accommodations=["Hostel", "Motel"],
    )

    assert resp.has_hotels is True
    for opt in resp.options:
        assert opt.property_type not in ("hostel", "motel")
    assert resp.hotel.property_type not in ("hostel", "motel")


def test_hotels_in_an_excluded_area_are_dropped():
    from app.schemas.hotels import HotelLocation, HotelOption, HotelSearchResponse
    from app.services.hotels import drop_excluded_hotels
    from recommendation_system.domain import LatLng
    from recommendation_system.search import ExcludedArea

    def option(id: str, lat: float) -> HotelOption:
        return HotelOption(id=id, name=id, price_per_night_usd=100, total_price_usd=100,
                           location=HotelLocation(latitude=lat, longitude=2.0))

    near, far = option("near", 41.0), option("far", 41.5)
    resp = HotelSearchResponse(has_hotels=True, hotel=near, options=[near, far], recommended_options=[near, far])
    kept = drop_excluded_hotels(resp, [ExcludedArea("x", "Old Town", LatLng(41.0, 2.0), 5.0)])
    assert [o.id for o in kept.options] == ["far"] and kept.hotel.id == "far"
    assert [o.id for o in kept.recommended_options] == ["far"]
    assert [o.id for o in resp.options] == ["near", "far"]  # the stored response is left whole
    gone = drop_excluded_hotels(resp, [ExcludedArea("x", "Everywhere", LatLng(41.2, 2.0), 100.0)])
    assert not gone.has_hotels and gone.hotel is None
