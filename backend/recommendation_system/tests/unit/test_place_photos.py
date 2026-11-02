"""Place photos for plan cards: Commons photos that name the place, Mapillary photos facing it, else nothing
(the card shows a map). Against httpx.MockTransport: no network."""

import asyncio
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from recommendation_system import geo
from recommendation_system.domain import LatLng
from recommendation_system.places import photos
from recommendation_system.places.photos import (
    PlacePhoto,
    PlacePhotoFinder,
    bearing_deg,
    evaluate_scenic_photo,
    extract_photo_location,
    is_photo_outside_range,
    lookup_city_coordinates,
    pick_commons,
    pick_mapillary,
)

XAMPANYET = LatLng(41.38432, 2.18175)


@pytest.fixture(autouse=True)
def _fresh_cache() -> None:
    photos.clear_cache()


def _commons_page(title: str, index: int, artist: str = "<a href='u'>Herodot</a>") -> dict[str, Any]:
    return {"title": title, "index": index, "imageinfo": [{
        "thumburl": f"https://upload.wikimedia.org/thumb/{index}.jpg",
        "descriptionurl": f"https://commons.wikimedia.org/wiki/{title}",
        "extmetadata": {"Artist": {"value": artist}, "LicenseShortName": {"value": "CC BY-SA 4.0"}},
    }]}


def test_commons_needs_the_place_named_in_the_file():
    pages = [
        _commons_page("File:Akai MPC Live (2017).jpg", 1),  # nearest, but not the place
        _commons_page("File:Barcelona - El Xampanyet menu.jpg", 2),  # the place, but its menu
        _commons_page("File:Barcelona - El Xampanyet.jpg", 3),
    ]
    photo = pick_commons(pages, "El Xampanyet")
    assert photo is not None and photo.url.endswith("/3.jpg")
    assert photo.credit == "Herodot · CC BY-SA 4.0 · Wikimedia Commons"  # what CC BY-SA requires shown
    assert pick_commons(pages[:1], "El Xampanyet") is None
    assert pick_commons(pages, "Bar") is None  # nothing identifying to match on


def test_commons_matches_accents_and_skips_non_photos():
    pages = [_commons_page("File:Granja Viader map.svg", 1), _commons_page("File:466 Granja Viader, c. Xuclà 4-6.jpg", 2)]
    photo = pick_commons(pages, "Granja M. Viader")
    assert photo is not None and photo.url.endswith("/2.jpg")


def _street(image_id: str, at: LatLng, compass: float, pano: bool = False, captured: int = 0) -> dict[str, Any]:
    return {"id": image_id, "thumb_1024_url": f"https://mapillary.cdn/{image_id}.jpg", "is_pano": pano,
            "computed_geometry": {"type": "Point", "coordinates": [at.lng, at.lat]},
            "computed_compass_angle": compass, "captured_at": captured, "creator": {"username": "walker"}}


def test_mapillary_picks_a_camera_facing_the_place():
    across = geo.offset_km(XAMPANYET, 0, -0.03)  # 30 m west, so the place is due east
    facing = bearing_deg(across, XAMPANYET)
    images = [
        _street("away", across, (facing + 180) % 360),  # same spot, looking away
        _street("pano", across, facing, pano=True),  # 360°: not a usable thumbnail
        _street("far", geo.offset_km(XAMPANYET, 0, -0.045), facing),
        _street("good", across, facing + 20),
    ]
    photo = pick_mapillary(images, XAMPANYET)
    assert photo is not None and photo.source == "mapillary" and photo.url.endswith("good.jpg")
    assert photo.credit == "@walker · CC BY-SA · Mapillary" and photo.credit_url.endswith("pKey=good")
    assert pick_mapillary(images[:2], XAMPANYET) is None
    # Right at the door, any direction shows it.
    assert pick_mapillary([_street("door", geo.offset_km(XAMPANYET, 0, -0.005), 0)], XAMPANYET) is not None


def _finder(handler, token: str = "", pexels_key: str = "", unsplash_key: str = "") -> PlacePhotoFinder:
    return PlacePhotoFinder(
        httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        "Waypoint-tests",
        token or None,
        pexels_key or None,
        unsplash_key or None,
    )


def test_unsplash_is_first_source_and_cached():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            assert request.headers["Authorization"] == "Client-ID UNSPLASH_SECRET"
            assert "orientation=landscape" in str(request.url)
            return httpx.Response(200, json={
                "results": [{
                    "id": "unsplash-123",
                    "user": {
                        "name": "Jane Scenic",
                        "links": {"html": "https://unsplash.com/@janescenic"},
                    },
                    "links": {
                        "html": "https://unsplash.com/photos/unsplash-123",
                    },
                    "urls": {
                        "regular": "https://images.unsplash.com/photo-123.jpg",
                    }
                }]
            })
        return httpx.Response(200, json={"query": {"pages": {}}})

    finder = _finder(handler, token="MLY|tok", pexels_key="PEXELS_SECRET", unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert photo is not None
    assert photo.source == "unsplash"
    assert photo.url == "https://images.unsplash.com/photo-123.jpg"
    assert photo.credit == "Photo by Jane Scenic on Unsplash"
    assert photo.credit_url == "https://unsplash.com/photos/unsplash-123"
    assert calls == ["api.unsplash.com"]  # asked Unsplash first, skipped Pexels, Commons, Mapillary!

    # Second call is served from cache:
    cached_photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert cached_photo == photo
    assert len(calls) == 1


def test_unsplash_falls_through_to_pexels_when_rate_limited():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(429, json={"errors": ["Rate limit exceeded"]})
        if request.url.host == "api.pexels.com":
            return httpx.Response(200, json={
                "photos": [{
                    "id": 12345,
                    "photographer": "Jane Doe",
                    "url": "https://www.pexels.com/photo/12345",
                    "src": {
                        "large2x": "https://images.pexels.com/12345.jpg",
                    }
                }]
            })
        return httpx.Response(200, json={"query": {"pages": {}}})

    finder = _finder(handler, token="MLY|tok", pexels_key="PEXELS_SECRET", unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert photo is not None
    assert photo.source == "pexels"
    assert photo.url == "https://images.pexels.com/12345.jpg"
    assert calls == ["api.unsplash.com", "api.pexels.com"]


def test_pexels_is_secondary_source_and_cached():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.pexels.com":
            assert request.headers["Authorization"] == "PEXELS_SECRET"
            assert "orientation=landscape" in str(request.url)
            return httpx.Response(200, json={
                "photos": [{
                    "id": 12345,
                    "photographer": "Jane Doe",
                    "url": "https://www.pexels.com/photo/12345",
                    "src": {
                        "large2x": "https://images.pexels.com/12345.jpg",
                    }
                }]
            })
        return httpx.Response(200, json={"query": {"pages": {}}})

    finder = _finder(handler, token="MLY|tok", pexels_key="PEXELS_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert photo is not None
    assert photo.source == "pexels"
    assert photo.url == "https://images.pexels.com/12345.jpg"
    assert photo.credit == "Photo by Jane Doe on Pexels"
    assert calls == ["api.pexels.com"]  # asked Pexels first when no Unsplash key

    # Second call is served from cache:
    cached_photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert cached_photo == photo
    assert len(calls) == 1


def test_activities_never_query_unsplash_or_pexels():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "commons.wikimedia.org":
            return httpx.Response(200, json={"query": {"pages": {"1": _commons_page("File:El Xampanyet.jpg", 1)}}})
        return httpx.Response(200, json={"data": []})

    finder = _finder(handler, token="MLY|tok", pexels_key="PEXELS_SECRET", unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find("El Xampanyet", XAMPANYET))
    assert photo is not None
    assert photo.source == "wikimedia"
    # Never called Unsplash or Pexels for an individual itinerary activity!
    assert "api.unsplash.com" not in calls
    assert "api.pexels.com" not in calls
    assert "commons.wikimedia.org" in calls


def test_find_by_query_destination():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(200, json={
                "results": [{
                    "id": "unsplash-positano",
                    "user": {"name": "Explorer", "links": {"html": "https://unsplash.com/@explorer"}},
                    "links": {"html": "https://unsplash.com/photos/positano"},
                    "urls": {"regular": "https://images.unsplash.com/positano.jpg"},
                }]
            })
        return httpx.Response(404)

    finder = _finder(handler, unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_by_query("Positano, Italy"))
    assert photo is not None
    assert photo.source == "unsplash"
    assert photo.url == "https://images.unsplash.com/positano.jpg"
    assert photo.credit == "Photo by Explorer on Unsplash"


def test_destination_photo_rate_limited_defaults_to_default_photo_and_skips_other_sources():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(429, json={"errors": ["Rate limit exceeded"]})
        if request.url.host == "api.pexels.com":
            return httpx.Response(429, json={"error": "Rate limit exceeded"})
        # Should NOT be reached for trip destinations!
        return httpx.Response(200, json={"query": {"pages": {"1": _commons_page("File:Rome.jpg", 1)}}})

    finder = _finder(handler, token="MLY|tok", pexels_key="PEXELS_SECRET", unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Rome, Italy"))
    assert photo is not None
    assert photo.source == "default"
    assert "photo-1488646953014" in photo.url  # default fallback photo
    assert photo.credit == "Unsplash"
    assert calls == ["api.unsplash.com", "api.pexels.com"]  # strictly did not query commons or mapillary for the trip!


def test_commons_wins_over_street_level_and_is_remembered():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "commons.wikimedia.org":
            assert request.headers["User-Agent"] == "Waypoint-tests"
            return httpx.Response(200, json={"query": {"pages": {"1": _commons_page("File:El Xampanyet.jpg", 1)}}})
        across = geo.offset_km(XAMPANYET, 0, -0.03)
        return httpx.Response(200, json={"data": [_street("s", across, bearing_deg(across, XAMPANYET))]})

    finder = _finder(handler, token="MLY|tok")
    photo = asyncio.run(finder.find("El Xampanyet", XAMPANYET))
    assert photo is not None and photo.source == "wikimedia"
    assert sorted(calls) == ["commons.wikimedia.org", "graph.mapillary.com"]  # asked at the same time
    assert asyncio.run(finder.find("El Xampanyet", XAMPANYET)) == photo and len(calls) == 2  # cached


def test_no_photo_anywhere_is_none_and_remembered():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        return httpx.Response(200, json={"query": {"pages": {}}})

    finder = _finder(handler)  # no Mapillary token: only Commons is asked
    assert asyncio.run(finder.find("Les Truites", XAMPANYET)) is None
    assert asyncio.run(finder.find("Les Truites", XAMPANYET)) is None
    assert calls == ["commons.wikimedia.org"]


def test_a_throttled_lookup_is_not_remembered():
    responses = iter([httpx.Response(429), httpx.Response(200, json={"query": {"pages": {
        "1": _commons_page("File:Les Truites, Barcelona.jpg", 1)}}})])
    finder = _finder(lambda request: next(responses))
    assert asyncio.run(finder.find("Les Truites", XAMPANYET)) is None  # Wikimedia said "slow down"
    photo = asyncio.run(finder.find("Les Truites", XAMPANYET))  # asked again, not served a cached miss
    assert photo is not None and photo.source == "wikimedia"


def test_a_failed_lookup_is_not_settled_but_nothing_found_is():
    failed = _finder(lambda request: httpx.Response(429))
    assert asyncio.run(failed.find_settled("Les Truites", XAMPANYET)) == (None, False)
    empty = _finder(lambda request: httpx.Response(200, json={"query": {"pages": {}}}))
    assert asyncio.run(empty.find_settled("Els Quatre Gats", XAMPANYET)) == (None, True)


def test_place_photo_endpoint(monkeypatch):
    from app import dependencies
    from app.main import app
    from recommendation_system.api.dependencies import get_photo_finder

    class FakeFinder:
        async def find(self, name: str, location: LatLng):
            if name == "El Xampanyet":
                return PlacePhoto("https://img/x.jpg", "wikimedia", "Herodot · CC BY-SA 4.0 · Wikimedia Commons", "https://c/x")
            return None

    app.dependency_overrides[get_photo_finder] = lambda: FakeFinder()
    app.dependency_overrides[dependencies.optional_profile] = lambda: dependencies.GUEST_PROFILE
    try:
        client = TestClient(app)  # guests too: shared trips show photos
        found = client.get("/locations/place-photo", params={"name": "El Xampanyet", "lat": 41.38, "lng": 2.18}).json()
        assert found == {"imageUrl": "https://img/x.jpg", "source": "wikimedia",
                         "credit": "Herodot · CC BY-SA 4.0 · Wikimedia Commons", "creditUrl": "https://c/x"}
        none = client.get("/locations/place-photo", params={"name": "Les Truites", "lat": 41.38, "lng": 2.18}).json()
        assert none == {"imageUrl": None, "source": None, "credit": None, "creditUrl": None}
        assert client.get("/locations/place-photo", params={"name": "x", "lat": 95, "lng": 2}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_place_photos_batch_answers_in_order_and_survives_a_failure(monkeypatch):
    from app import dependencies
    from app.main import app
    from recommendation_system.api.dependencies import get_photo_finder

    class FakeFinder:
        async def find(self, name: str, location: LatLng):
            if name == "Broken":
                raise RuntimeError("Commons down")
            if name == "El Xampanyet":
                return PlacePhoto("https://img/x.jpg", "wikimedia", "Herodot", "https://c/x")
            return None

    app.dependency_overrides[get_photo_finder] = lambda: FakeFinder()
    app.dependency_overrides[dependencies.optional_profile] = lambda: dependencies.GUEST_PROFILE
    try:
        client = TestClient(app)
        places = [{"name": n, "lat": 41.38, "lng": 2.18} for n in ("Les Truites", "Broken", "El Xampanyet")]
        res = client.post("/locations/place-photos", json={"places": places})
        assert res.status_code == 200, res.text
        assert [p["imageUrl"] for p in res.json()["photos"]] == [None, None, "https://img/x.jpg"]
        too_many = [{"name": f"P{i}", "lat": 41.38, "lng": 2.18} for i in range(13)]
        assert client.post("/locations/place-photos", json={"places": too_many}).status_code == 422
    finally:
        app.dependency_overrides.clear()


def test_place_photos_with_a_trip_are_stored_on_its_places(monkeypatch):
    from app import dependencies
    from app.main import app
    from recommendation_system.api import locations
    from recommendation_system.api.dependencies import get_photo_finder

    class FakeFinder:
        async def find(self, name: str, location: LatLng):
            return PlacePhoto("https://img/x.jpg", "mapillary", "Someone", "https://c/x") if name == "Bar Omar" else None

    class Trip:
        is_public, visibility, shared_user_ids = False, "private", []

        def __init__(self, members):
            self.trip_members = members

    stored: list = []
    monkeypatch.setattr(locations, "_photo_access", {})
    monkeypatch.setattr(locations, "get_db", lambda: None)
    monkeypatch.setattr(locations.repo, "save_place_photos", lambda db, trip_id, photos: stored.append((trip_id, photos)))
    app.dependency_overrides[get_photo_finder] = lambda: FakeFinder()
    app.dependency_overrides[dependencies.optional_profile] = lambda: dependencies.GUEST_PROFILE
    places = [{"name": "Bar Omar", "lat": 41.39, "lng": 2.14, "placeId": "osm_N1"},
              {"name": "Les Truites", "lat": 41.38, "lng": 2.18, "placeId": "osm_N2"},
              {"name": "No id", "lat": 41.38, "lng": 2.18}]
    try:
        client = TestClient(app)
        guest = dependencies.GUEST_PROFILE.uid
        monkeypatch.setattr(locations.trips_repo, "get_trip", lambda db, trip_id: Trip({guest: object()}))
        assert client.post("/locations/place-photos", json={"places": places, "tripId": "trip-1"}).status_code == 200
        assert len(stored) == 1
        trip_id, photos = stored[0]
        assert trip_id == "trip-1" and set(photos) == {"osm_N1", "osm_N2"}
        assert photos["osm_N1"]["imageUrl"] == "https://img/x.jpg" and photos["osm_N1"]["photoChecked"]
        assert photos["osm_N2"] == {"imageUrl": None, "imageCredit": None, "imageCreditUrl": None, "photoChecked": True}

        # The next batch doesn't read the trip again: who may store photos on it is remembered for a few minutes.
        def no_read(db, trip_id):
            raise AssertionError("the trip was read again")
        monkeypatch.setattr(locations.trips_repo, "get_trip", no_read)
        assert client.post("/locations/place-photos", json={"places": places, "tripId": "trip-1"}).status_code == 200
        assert len(stored) == 2

        # Someone who can't see the trip doesn't write to it.
        locations._photo_access.clear()
        monkeypatch.setattr(locations.trips_repo, "get_trip", lambda db, trip_id: Trip({}))
        assert client.post("/locations/place-photos", json={"places": places, "tripId": "trip-1"}).status_code == 200
        assert len(stored) == 2
    finally:
        app.dependency_overrides.clear()


def test_evaluate_scenic_photo_rejects_people_and_non_scenic():
    # People and portraits
    assert evaluate_scenic_photo("Woman walking in street holding coffee")[0] is False
    assert evaluate_scenic_photo("Portrait of a smiling man in Paris")[0] is False
    assert evaluate_scenic_photo("Girl taking a selfie at landmark")[0] is False
    assert evaluate_scenic_photo("Group of tourists posing for photo")[0] is False
    assert evaluate_scenic_photo("Fashion model in swimsuit on beach")[0] is False
    assert evaluate_scenic_photo("Crowd of pedestrians walking", tags=["people", "street"])[0] is False

    # Food, drinks, pets, interiors
    assert evaluate_scenic_photo("Delicious croissant and espresso coffee")[0] is False
    assert evaluate_scenic_photo("Laptop and smartphone on office desk")[0] is False
    assert evaluate_scenic_photo("Cute dog sleeping in cozy bedroom")[0] is False

    # Excluded topics
    assert evaluate_scenic_photo("View of the city", topics=["people"])[0] is False
    assert evaluate_scenic_photo("View of the city", topics=["food-drink"])[0] is False
    assert evaluate_scenic_photo("View of the city", topics=["portraits"])[0] is False


def test_evaluate_scenic_photo_accepts_scenic_types():
    # Cityscapes and skylines
    allowed, score = evaluate_scenic_photo("Panoramic city skyline with illuminated skyscrapers at dusk")
    assert allowed is True
    assert score > 0

    # Nature and landscapes
    allowed, score = evaluate_scenic_photo("Lush green mountain valley with river and forest under sunset")
    assert allowed is True
    assert score > 0

    # Coast and beaches
    allowed, score = evaluate_scenic_photo("Aerial view of rocky coastline and turquoise ocean waters")
    assert allowed is True
    assert score > 0

    # Tourist Attractions, Outdoors, and Nature queries
    allowed, score = evaluate_scenic_photo("Famous tourist attraction in historic city center")
    assert allowed is True
    assert score > 0

    allowed, score = evaluate_scenic_photo("Stunning outdoors scenery along hiking trail")
    assert allowed is True
    assert score > 0

    allowed, score = evaluate_scenic_photo("Pristine nature reserve with alpine lake")
    assert allowed is True
    assert score > 0

    # Confirm tourist attraction isn't accidentally rejected by tourist filter,
    # but actual tourists at a tourist attraction are still rejected
    assert evaluate_scenic_photo("Popular tourist attraction")[0] is True
    assert evaluate_scenic_photo("Group of tourists posing at tourist attraction")[0] is False

    # Style boosting
    _, score_neutral = evaluate_scenic_photo("Mountain landscape with pine trees")
    _, score_nature = evaluate_scenic_photo("Mountain landscape with pine trees", style="nature")
    assert score_nature > score_neutral

    _, score_city_neutral = evaluate_scenic_photo("Historic tourist attraction and architecture")
    _, score_city_boosted = evaluate_scenic_photo("Historic tourist attraction and architecture", style="sightseeing")
    assert score_city_boosted > score_city_neutral


def test_find_destination_photo_skips_people_and_selects_scenic():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(200, json={
                "results": [
                    {
                        "id": "unsplash-person",
                        "alt_description": "Woman smiling in front of Eiffel Tower",
                        "user": {"name": "Tourist", "links": {"html": "https://unsplash.com/@tourist"}},
                        "links": {"html": "https://unsplash.com/photos/person"},
                        "urls": {"regular": "https://images.unsplash.com/person.jpg"},
                    },
                    {
                        "id": "unsplash-scenic",
                        "alt_description": "Aerial view of Paris city skyline and Seine river at sunset",
                        "user": {"name": "Photographer", "links": {"html": "https://unsplash.com/@photo"}},
                        "links": {"html": "https://unsplash.com/photos/scenic"},
                        "urls": {"regular": "https://images.unsplash.com/scenic.jpg"},
                    },
                ]
            })
        return httpx.Response(404)

    finder = _finder(handler, unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Paris, France"))
    assert photo is not None
    assert photo.source == "unsplash"
    # Ensured the person was skipped and the scenic cityscape was picked!
    assert photo.url == "https://images.unsplash.com/scenic.jpg"
    assert photo.credit == "Photo by Photographer on Unsplash"


def test_find_destination_photo_falls_through_when_all_are_people():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            # Only photos of people on Unsplash
            return httpx.Response(200, json={
                "results": [
                    {
                        "id": "unsplash-1",
                        "alt_description": "Portrait of a woman smiling",
                        "urls": {"regular": "https://images.unsplash.com/person1.jpg"},
                    },
                    {
                        "id": "unsplash-2",
                        "alt_description": "Crowd of people at festival",
                        "urls": {"regular": "https://images.unsplash.com/person2.jpg"},
                    },
                ]
            })
        if request.url.host == "api.pexels.com":
            # Pexels has scenic landscape
            return httpx.Response(200, json={
                "photos": [
                    {
                        "id": 999,
                        "alt": "Panoramic view of Lake Como mountains and water",
                        "photographer": "Scenic Explorer",
                        "url": "https://www.pexels.com/photo/lake-como-scenic-mountains-999",
                        "src": {"large2x": "https://images.pexels.com/lake-como.jpg"},
                    }
                ]
            })
        return httpx.Response(404)

    finder = _finder(handler, pexels_key="PEXELS_SECRET", unsplash_key="UNSPLASH_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Lake Como"))
    assert photo is not None
    assert photo.source == "pexels"
    assert photo.url == "https://images.pexels.com/lake-como.jpg"
    assert calls == ["api.unsplash.com", "api.pexels.com"]


def test_extract_photo_location_and_range_check():
    # Direct Unsplash GPS coordinates in Paris
    paris_item = {
        "id": "paris-1",
        "location": {
            "name": "Paris, France",
            "position": {"latitude": 48.8584, "longitude": 2.2945},
        },
    }
    paris_pt = LatLng(48.8566, 2.3522)
    extracted = extract_photo_location(paris_item)
    assert extracted is not None
    assert abs(extracted.lat - 48.8584) < 0.001
    assert abs(extracted.lng - 2.2945) < 0.001
    assert is_photo_outside_range(paris_item, paris_pt, max_range_km=50.0) is False

    # Photo in Las Vegas (>8000 km from Paris)
    vegas_item = {
        "id": "vegas-1",
        "location": {
            "name": "Paris Las Vegas Hotel & Casino",
            "position": {"latitude": 36.1125, "longitude": -115.1707},
        },
    }
    extracted_vegas = extract_photo_location(vegas_item)
    assert extracted_vegas is not None
    assert is_photo_outside_range(vegas_item, paris_pt, max_range_km=50.0) is True

    # Photo without GPS coords but alt mentions another city far away
    far_text_item = {
        "id": "far-1",
        "alt_description": "Replica of Eiffel Tower in Tokyo, Japan at sunset",
    }
    assert is_photo_outside_range(far_text_item, paris_pt, max_range_km=50.0) is True


def test_find_destination_photo_skips_out_of_range_photos():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            return httpx.Response(200, json={
                "results": [
                    {
                        "id": "unsplash-vegas",
                        "alt_description": "Eiffel Tower casino replica on Las Vegas strip",
                        "location": {
                            "name": "Las Vegas, Nevada",
                            "position": {"latitude": 36.1125, "longitude": -115.1707},
                        },
                        "urls": {"regular": "https://images.unsplash.com/vegas-replica.jpg"},
                    },
                    {
                        "id": "unsplash-paris",
                        "alt_description": "Scenic view of Eiffel Tower and Seine river in Paris",
                        "location": {
                            "name": "Paris, France",
                            "position": {"latitude": 48.8584, "longitude": 2.2945},
                        },
                        "user": {"name": "Paris Explorer", "links": {"html": "https://unsplash.com/@paris"}},
                        "urls": {"regular": "https://images.unsplash.com/paris-real.jpg"},
                    },
                ]
            })
        return httpx.Response(404)

    finder = _finder(handler, unsplash_key="UNSPLASH_SECRET")
    # Query destination photo for Paris, France
    photo = asyncio.run(finder.find_destination_photo("Paris, France"))
    assert photo is not None
    assert photo.source == "unsplash"
    # Vegas replica was skipped due to exceeding range, genuine Paris photo was picked
    assert photo.url == "https://images.unsplash.com/paris-real.jpg"
    assert photo.credit == "Photo by Paris Explorer on Unsplash"


def test_find_destination_photo_falls_through_when_all_are_outside_range():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "api.unsplash.com":
            # All results are far outside Paris range
            return httpx.Response(200, json={
                "results": [
                    {
                        "id": "unsplash-texas",
                        "alt_description": "Eiffel Tower in Paris Texas with cowboy hat",
                        "location": {
                            "position": {"latitude": 33.6609, "longitude": -95.5555},
                        },
                        "urls": {"regular": "https://images.unsplash.com/texas.jpg"},
                    },
                ]
            })
        if request.url.host == "api.pexels.com":
            # Pexels has genuine Paris photo
            return httpx.Response(200, json={
                "photos": [
                    {
                        "id": 888,
                        "alt": "Panoramic view of Paris skyline at sunset",
                        "url": "https://www.pexels.com/photo/paris-skyline-888",
                        "photographer": "French Artist",
                        "src": {"large2x": "https://images.pexels.com/paris-pexels.jpg"},
                    }
                ]
            })
        return httpx.Response(404)

    finder = _finder(handler, unsplash_key="UNSPLASH_SECRET", pexels_key="PEXELS_SECRET")
    photo = asyncio.run(finder.find_destination_photo("Paris, France", location=LatLng(48.8566, 2.3522)))
    assert photo is not None
    assert photo.source == "pexels"
    assert photo.url == "https://images.pexels.com/paris-pexels.jpg"
    assert calls == ["api.unsplash.com", "api.pexels.com"]


