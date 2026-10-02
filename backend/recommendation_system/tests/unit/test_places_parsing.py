"""GooglePlacesClient request/response handling against httpx.MockTransport (no network)."""

import asyncio

import httpx
import pytest

from app.errors import PlacesUnavailable
from recommendation_system.domain import LatLng
from recommendation_system.places import GooglePlacesClient


def _google_client(config, handler) -> GooglePlacesClient:
    return GooglePlacesClient(api_key="test", config=config, http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def test_google_client_parses_nearby_search(config):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers["X-Goog-Api-Key"] == "test"
        assert "places.rating" in request.headers["X-Goog-FieldMask"]
        return httpx.Response(200, json={"places": [{
            "id": "abc", "displayName": {"text": "Museu Picasso"},
            "location": {"latitude": 41.385, "longitude": 2.181},
            "types": ["museum", "tourist_attraction"], "primaryType": "museum",
            "rating": 4.4, "userRatingCount": 31000, "priceLevel": "PRICE_LEVEL_MODERATE",
            "regularOpeningHours": {"periods": [{"open": {"day": 2, "hour": 10, "minute": 0},
                                                 "close": {"day": 2, "hour": 19, "minute": 0}}]},
            "businessStatus": "OPERATIONAL",
        }]})

    client = _google_client(config, handler)
    [place] = asyncio.run(client.search_nearby(LatLng(41.38, 2.17), 5, ["museum"]))
    assert (place.id, place.name, place.price_level, place.user_rating_count) == ("abc", "Museu Picasso", 2, 31000)
    assert place.is_open_for(2, 11 * 60, 12 * 60) and not place.is_open_for(3, 11 * 60, 12 * 60)
    assert client.request_count == 1


def test_google_client_parses_routes(config):
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json={"routes": [{
            "polyline": {"encodedPolyline": "_p~iF~ps|U_ulLnnqC_mqNvxq`@"},
            "legs": [{"distanceMeters": 250000, "duration": "9000s"}, {"distanceMeters": 600000, "duration": "21600s"}],
        }]})

    route = asyncio.run(_google_client(config, handler).compute_route([LatLng(0, 0), LatLng(1, 1), LatLng(2, 2)]))
    assert [(l.distance_km, l.duration_min) for l in route.legs] == [(250, 150), (600, 360)]
    assert len(route.polyline) == 3


def test_google_client_errors_become_places_unavailable(config):
    client = _google_client(config, lambda request: httpx.Response(403, json={"error": "denied"}))
    with pytest.raises(PlacesUnavailable):
        asyncio.run(client.search_nearby(LatLng(0, 0), 5, ["museum"]))


def test_missing_api_key_is_places_unavailable(config):
    client = GooglePlacesClient(api_key="", config=config)
    with pytest.raises(PlacesUnavailable):
        asyncio.run(client.autocomplete("Barcelona"))


def test_live_http_is_blocked_in_tests(config):
    client = GooglePlacesClient(api_key="real-looking-key", config=config)
    with pytest.raises(RuntimeError, match="Live HTTP call blocked"):
        asyncio.run(client.search_nearby(LatLng(0, 0), 5, ["museum"]))


def _prediction(place_id: str, main: str, full: str, types: list[str]) -> dict:
    return {"placePrediction": {"placeId": place_id, "text": {"text": full}, "types": types,
                                "structuredFormat": {"mainText": {"text": main}}}}


def test_autocomplete_keeps_areas_and_drops_businesses(config):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path.endswith("places:autocomplete")
        return httpx.Response(200, json={"suggestions": [
            _prediction("campnou", "Spotify Camp Nou", "Spotify Camp Nou, Barcelona, Spain", ["stadium"]),
            _prediction("bcn", "Barcelona", "Barcelona, Spain", ["locality", "political", "geocode"]),
            _prediction("bcn-airport", "Barcelona Airport", "Barcelona Airport, El Prat", ["airport"]),
            _prediction("bcn-prov", "Barcelona", "Barcelona, Spain", ["administrative_area_level_2", "political"]),
        ]})

    options = asyncio.run(_google_client(config, handler).autocomplete("barcelona"))
    assert [(o.place_id, o.description) for o in options] == [("bcn", "Barcelona, Spain"), ("bcn-prov", "Barcelona, Spain")]


def test_place_area_loads_the_picked_place_by_id(config):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.path == "/v1/places/bcn"
        assert "viewport" in request.headers["X-Goog-FieldMask"]
        return httpx.Response(200, json={
            "id": "bcn", "displayName": {"text": "Barcelona"}, "types": ["locality", "political"],
            "location": {"latitude": 41.3874, "longitude": 2.1686},
            "viewport": {"low": {"latitude": 41.32, "longitude": 2.05}, "high": {"latitude": 41.47, "longitude": 2.23}},
        })

    stop = asyncio.run(_google_client(config, handler).place_area("bcn", 0, "Barcelona"))
    assert (stop.name, stop.place_id, stop.query) == ("Barcelona", "bcn", "Barcelona")
    assert stop.viewport == (LatLng(41.32, 2.05), LatLng(41.47, 2.23))
    assert "locality" in stop.types


def test_unknown_place_id_is_none(config):
    client = _google_client(config, lambda request: httpx.Response(404, json={"error": {"status": "NOT_FOUND"}}))
    assert asyncio.run(client.place_area("nope", 0, "x")) is None


def test_google_client_text_search(config):
    def handler(request: httpx.Request) -> httpx.Response:
        assert "locationBias" in request.read().decode()
        return httpx.Response(200, json={"places": [{
            "id": "sf", "displayName": {"text": "Sagrada Família"},
            "location": {"latitude": 41.4036, "longitude": 2.1744}, "types": ["church"], "primaryType": "church",
        }]})

    [place] = asyncio.run(_google_client(config, handler).search_text(
        "top tourist attractions in Barcelona", LatLng(41.3874, 2.1686), 9))
    assert place.name == "Sagrada Família"
