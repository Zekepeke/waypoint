import httpx
import pytest

from app.services.places import PlacesService


@pytest.mark.anyio
async def test_places_service_unconfigured():
    service = PlacesService(api_key="")
    assert not service.is_configured()
    results = await service.search_places("Chicago")
    assert results == []
    route = await service.calculate_route_travel_time(41.87, -87.62, 43.03, -87.90)
    assert route is None


@pytest.mark.anyio
async def test_places_service_search_places_mock():
    mock_data = {
        "results": [
            {
                "place_id": "chicago-1",
                "name": "Millennium Park",
                "formatted_address": "201 E Randolph St, Chicago, IL 60602",
                "geometry": {"location": {"lat": 41.8826, "lng": -87.6226}},
                "types": ["tourist_attraction", "park"],
                "rating": 4.8,
                "photos": [{"photo_reference": "photo-ref-123"}],
            }
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert "key=fake-key" in str(request.url)
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = PlacesService(api_key="fake-key", client=client)
        assert service.is_configured()

        results = await service.search_places("Millennium Park")
        assert len(results) == 1
        assert results[0].id == "chicago-1"
        assert results[0].name == "Millennium Park"
        assert results[0].latitude == 41.8826
        assert results[0].longitude == -87.6226
        assert "photo-ref-123" in (results[0].image_url or "")
        assert results[0].rating == 4.8


@pytest.mark.anyio
async def test_calculate_route_travel_time_mock():
    mock_route_data = {
        "routes": [
            {
                "distanceMeters": 148000,
                "duration": "5400s",
            }
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Goog-Api-Key"] == "fake-key"
        return httpx.Response(200, json=mock_route_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = PlacesService(api_key="fake-key", client=client)
        route = await service.calculate_route_travel_time(41.88, -87.62, 43.03, -87.90)

        assert route is not None
        assert route.distance_meters == 148000
        assert route.duration_seconds == 5400
        assert route.duration_text == "1h 30m"
        assert "mi" in route.distance_text
