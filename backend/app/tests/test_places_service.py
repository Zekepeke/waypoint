import httpx
import pytest

from app.services.places import PlacesService
from recommendation_system import geo
from recommendation_system.domain import LatLng


@pytest.mark.anyio
async def test_places_service_unconfigured():
    service = PlacesService(geoapify_key="")
    assert not service.is_configured()
    results = await service.search_places("Chicago")
    assert results == []
    route = await service.calculate_route_travel_time(41.87, -87.62, 43.03, -87.90)
    assert route is None


@pytest.mark.anyio
async def test_places_service_search_places_mock():
    mock_data = {
        "features": [
            {
                "properties": {
                    "place_id": "51chicago1",
                    "name": "Millennium Park",
                    "formatted": "Millennium Park, 201 E Randolph St, Chicago, IL 60602, United States of America",
                    "lat": 41.8826,
                    "lon": -87.6226,
                    "result_type": "amenity",
                    "category": "leisure.park",
                }
            }
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.geoapify.com" and request.url.path == "/v1/geocode/search"
        assert request.url.params["apiKey"] == "fake-key"
        assert request.url.params["text"] == "Millennium Park"
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = PlacesService(geoapify_key="fake-key", client=client)
        assert service.is_configured()

        results = await service.search_places("Millennium Park")
        assert len(results) == 1
        assert results[0].id == "51chicago1"
        assert results[0].name == "Millennium Park"
        assert results[0].latitude == 41.8826
        assert results[0].longitude == -87.6226
        assert results[0].types == ["amenity", "leisure.park"]
        assert results[0].rating is None  # open data has no ratings


@pytest.mark.anyio
async def test_calculate_route_travel_time_mock():
    line = [LatLng(41.88, -87.62), LatLng(42.5, -87.8), LatLng(43.03, -87.90)]

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.mapbox.com"
        assert request.url.params["access_token"] == "fake-mapbox"
        return httpx.Response(200, json={"code": "Ok", "routes": [
            {"geometry": geo.encode_polyline(line, 6), "legs": [{"distance": 148000, "duration": 5400}]},
        ]})

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = PlacesService(geoapify_key="fake-key", mapbox_token="fake-mapbox", client=client)
        route = await service.calculate_route_travel_time(41.88, -87.62, 43.03, -87.90)

        assert route is not None
        assert route.distance_meters == 148000
        assert route.duration_seconds == 5400
        assert route.duration_text == "1h 30m"
        assert "mi" in route.distance_text
        assert route.points[0] == {"lat": 41.88, "lng": -87.62}
        # The frontend decodes precision-5 polylines.
        assert geo.decode_polyline(route.overview_polyline or "") == line
