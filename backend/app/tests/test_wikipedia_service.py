from typing import Any
import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.services.wikipedia import WikipediaService
from recommendation_system.schemas import (
    Activity,
    Day,
    LatLngOut,
    Recommendation,
    StopOut,
)


@pytest.mark.anyio
async def test_wikipedia_service_disabled_by_default():
    service = WikipediaService()
    assert not service.enabled
    assert not service.is_enabled()
    assert await service.get_photo_url("Space Needle") is None
    assert await service.get_photo_url("") is None


@pytest.mark.anyio
async def test_wikipedia_service_empty_query():
    service = WikipediaService(enabled=True)
    url = await service.get_photo_url("")
    assert url is None

    url_spaces = await service.get_photo_url("   ")
    assert url_spaces is None


@pytest.mark.anyio
async def test_wikipedia_service_search_success():
    mock_search_data: dict[str, Any] = {
        "query": {
            "pages": {
                "12345": {
                    "pageid": 12345,
                    "title": "Space Needle",
                    "index": 1,
                    "thumbnail": {
                        "source": "https://upload.wikimedia.org/wikipedia/commons/thumb/space_needle.jpg",
                        "width": 600,
                        "height": 450,
                    },
                }
            }
        }
    }

    call_count = 0

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        assert "action=query" in str(request.url)
        assert "Space+Needle" in str(request.url) or "Space%20Needle" in str(request.url)
        return httpx.Response(200, json=mock_search_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)

        photo_url = await service.get_photo_url("Space Needle")
        assert photo_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/space_needle.jpg"
        assert call_count == 1

        # Test caching: second call should not make a new request
        cached_url = await service.get_photo_url("Space Needle")
        assert cached_url == photo_url
        assert call_count == 1


@pytest.mark.anyio
async def test_wikipedia_service_geosearch_fallback():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "generator=search" in url_str:
            # First search yields no thumbnails
            return httpx.Response(200, json={"query": {"pages": {}}})
        if "generator=geosearch" in url_str:
            assert "ggscoord=47.6205%7C-122.3493" in url_str or "ggscoord=47.6205|-122.3493" in url_str
            return httpx.Response(
                200,
                json={
                    "query": {
                        "pages": {
                            "999": {
                                "pageid": 999,
                                "title": "Seattle Center",
                                "thumbnail": {
                                    "source": "https://upload.wikimedia.org/wikipedia/commons/thumb/seattle_center.jpg"
                                },
                            }
                        }
                    }
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)
        photo_url = await service.get_photo_url("Local Cafe", location=(47.6205, -122.3493))
        assert photo_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/seattle_center.jpg"


@pytest.mark.anyio
async def test_wikipedia_service_rest_summary_fallback():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "api.php" in url_str:
            return httpx.Response(200, json={"query": {"pages": {}}})
        if "page/summary" in url_str:
            return httpx.Response(
                200,
                json={
                    "title": "Pike Place Market",
                    "thumbnail": {
                        "source": "https://upload.wikimedia.org/wikipedia/commons/thumb/pike_place.jpg"
                    },
                },
            )
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)
        photo_url = await service.get_photo_url("Pike Place Market")
        assert photo_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/pike_place.jpg"


@pytest.mark.anyio
async def test_wikipedia_service_enrich_activities_and_days():
    mock_data = {
        "query": {
            "pages": {
                "1": {
                    "pageid": 1,
                    "title": "Place",
                    "thumbnail": {"source": "https://upload.wikimedia.org/wikipedia/commons/thumb/place.jpg"},
                }
            }
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)

        act1 = Activity(
            place_id="act-1",
            name="Museum of Pop Culture",
            category="museums",
            start_time="10:00",
            end_time="12:00",
            location=LatLngOut(lat=47.6215, lng=-122.3482),
        )
        act2 = Activity(
            place_id="act-2",
            name="Already Has Photo",
            category="food",
            start_time="12:30",
            end_time="13:30",
            image_url="https://example.com/custom.jpg",
        )

        day = Day(
            date="2026-07-10",
            day_index=0,
            kind="explore",
            stop_name="Seattle",
            activities=[act1, act2],
            pillar_name="Space Needle",
        )

        stop = StopOut(
            index=0,
            query="Seattle",
            name="Seattle",
            location=LatLngOut(lat=47.6062, lng=-122.3321),
            radius_km=15.0,
        )

        await service.enrich_days([day], stops=[stop])

        assert act1.image_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/place.jpg"
        assert act2.image_url == "https://example.com/custom.jpg"
        assert day.image_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/place.jpg"
        assert stop.image_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/place.jpg"


@pytest.mark.anyio
async def test_wikipedia_service_enrich_recommendations():
    mock_data = {
        "query": {
            "pages": {
                "1": {
                    "pageid": 1,
                    "title": "Rec",
                    "thumbnail": {"source": "https://upload.wikimedia.org/wikipedia/commons/thumb/rec.jpg"},
                }
            }
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)

        rec = Recommendation(
            place_id="rec-1",
            name="Chihuly Garden and Glass",
            location=LatLngOut(lat=47.6206, lng=-122.3505),
            category="art",
            score=0.95,
            score_breakdown={},
            reasons=["Top art exhibit"],
            status="suggested",
            rank=1,
            segment="morning",
            fetched_at="2026-07-10T10:00:00Z",
        )

        await service.enrich_recommendations([rec])
        assert rec.image_url == "https://upload.wikimedia.org/wikipedia/commons/thumb/rec.jpg"


@pytest.mark.anyio
async def test_wikipedia_service_error_handling():
    async def mock_handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="Internal Server Error")

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WikipediaService(client=client, enabled=True)
        # Should not raise exception
        photo_url = await service.get_photo_url("Eiffel Tower")
        assert photo_url is None


def test_locations_photo_api_endpoint():
    client = TestClient(app)
    # Fast test without external network: empty query should fail validation
    res = client.get("/locations/photo?query=")
    assert res.status_code == 422


def test_locations_photo_api_disabled_by_default():
    client = TestClient(app)
    res = client.get("/locations/photo?query=Paris")
    assert res.status_code == 200
    assert res.json() == {"imageUrl": None}
