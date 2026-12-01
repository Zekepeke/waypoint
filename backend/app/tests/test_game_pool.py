"""Seeding the guessing game's pool: which places are kept, what their docs hold, the Commons and Mapillary lookups,
and writing to Firestore. Offline: the sources are stubbed, the HTTP lookups run against httpx.MockTransport."""

from __future__ import annotations

import asyncio
import json
import uuid
from typing import Optional

import httpx
import pytest

from app.repositories import game as repo
from app.services import game_pool
from app.services.game_pool_cities import CITIES, PoolCity
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng, LocationOption, Place
from recommendation_system.places.photos import PlacePhoto
from recommendation_system.places.wikimedia import commons_url

CONFIG = get_recommender_config()
BCN = PoolCity("Barcelona", "Spain", 41.3874, 2.1686)


def sight(qid: str, name: str, kind: str = "church", fame: int = 50, file: Optional[str] = None,
          lat: float = 41.40, lng: float = 2.17) -> Place:
    return Place(id=f"wd_{qid}", name=name, location=LatLng(lat, lng), types=(kind, "tourist_attraction"),
                 primary_type=kind, summary=f"{kind} in Barcelona, Spain", wikidata=qid, notability=fame,
                 image_url=commons_url(file if file is not None else f"{name}.jpg"))


def run(coro):  # type: ignore[no-untyped-def]
    return asyncio.run(coro)


# ---- what is kept ----


def test_rand_is_stable_for_a_place_and_spread_over_zero_to_one():
    assert game_pool.pool_rand("wd_Q48435") == game_pool.pool_rand("wd_Q48435")
    values = [game_pool.pool_rand(f"wd_Q{i}") for i in range(2000)]
    assert all(0 <= v < 1 for v in values) and 0.45 < sum(values) / len(values) < 0.55


@pytest.mark.parametrize("name,ok", [
    ("Sagrada Familia 03.jpg", True), ("Park Güell.JPEG", True), ("Barcelona locator map.png", False),
    ("Sagrada plan.jpg", False), ("Coat of arms.jpg", False), ("Diagram.svg", False), (None, False),
])
def test_only_real_photos_are_used(name, ok):
    assert game_pool.usable_file(name) is ok


def test_the_summary_is_the_articles_first_sentences_within_the_limit():
    about = "The Sagrada Família is a basilica. " + "It is very tall. " * 40
    summary = game_pool.short_summary(about, None, "Church", "Barcelona")
    assert summary.startswith("The Sagrada Família is a basilica.") and len(summary) <= game_pool.SUMMARY_MAX
    assert summary.endswith(".")
    assert game_pool.short_summary(None, "basilica in Barcelona", "Church", "Barcelona") == "Basilica in Barcelona."
    assert game_pool.short_summary(None, None, "Church", "Barcelona") == "Church in Barcelona."


@pytest.mark.parametrize("lead,clean", [
    ("The Eiffel Tower ( EYE-fəl; French: Tour Eiffel [tuʁ ɛfɛl] ) is a lattice tower.",
     "The Eiffel Tower is a lattice tower."),
    ("Kiyomizu-dera (Japanese: 清水寺; lit. 'Pure Water Monastery') is a Buddhist temple.",
     "Kiyomizu-dera is a Buddhist temple."),
    ("The Palais Garnier (French: [palɛ ɡaʁnje] , \"Garnier Palace\"), also known as Opéra Garnier, is an opera house.",
     "The Palais Garnier, also known as Opéra Garnier, is an opera house."),
    ("Notre-Dame de Paris (French: Cathédrale Notre-Dame de Paris French: [nɔtʁ(ə) dam də paʁi] : \"Our Lady\") is a "
     "cathedral.", "Notre-Dame de Paris is a cathedral."),
    ("Nijō Castle (二条城, Nijō-jō) is a flatland castle.", "Nijō Castle is a flatland castle."),
    ("The Golden Pavilion (the temple's best-known building) burned in 1950.",
     "The Golden Pavilion (the temple's best-known building) burned in 1950."),
])
def test_pronunciations_and_translations_are_dropped_from_the_summary(lead, clean):
    assert game_pool.short_summary(lead, None, "Landmark", "Paris") == clean


def test_the_most_famous_sights_are_kept_a_few_of_each_kind():
    found = [sight(f"Q{i}", f"Church {i}", fame=100 - i) for i in range(5)] + [
        sight("Q90", "Famous Museum", "museum", fame=60),
        sight("Q91", "Obscure Chapel", fame=5),
        sight("Q92", "El Famous Restaurant", "restaurant", fame=80),
        sight("Q93", "Map Only", fame=70, file="Barcelona locator map.svg"),
    ]
    report = game_pool.SeedReport()
    chosen = game_pool.choose_landmarks(found, CONFIG, report, per_city=8, per_category=3)
    assert [p.name for p, _ in chosen] == ["Church 0", "Church 1", "Church 2", "Famous Museum"]
    assert {c for _, c in chosen} == {"worship", "museum"}
    assert report.left_out["enough of that kind in the city"] == 2
    assert report.left_out["not famous enough"] == 1 and report.left_out["no usable photo"] == 1
    assert report.left_out["a restaurant, not a sight"] == 1


def test_the_city_list_is_worldwide_and_well_formed():
    assert len({c.name for c in CITIES}) == len(CITIES)
    assert len({c.country for c in CITIES}) >= 35
    assert all(-90 <= c.lat <= 90 and -180 <= c.lng <= 180 and 0 < c.radius_km <= 10 for c in CITIES)
    for continent_point in [(48, 2), (35, 139), (-1, 36), (40, -74), (-33, -70), (-33, 151)]:
        assert any(abs(c.lat - continent_point[0]) < 5 and abs(c.lng - continent_point[1]) < 5 for c in CITIES)


# ---- building the pool ----


class StubClient:
    def __init__(self, by_city: dict[str, list[Place]], options: Optional[list[LocationOption]] = None,
                 failing: tuple[str, ...] = ()) -> None:
        self.by_city, self.options, self.failing = by_city, options or [], failing
        self.autocompleted: list[str] = []

    async def search_landmarks(self, center: LatLng, radius_km: float) -> list[Place]:
        city = next(c for c in CITIES + [BCN] if (c.lat, c.lng) == (center.lat, center.lng))
        if city.name in self.failing:
            raise httpx.ConnectTimeout("slow")
        return self.by_city.get(city.name, [])

    async def autocomplete(self, text: str) -> list[LocationOption]:
        self.autocompleted.append(text)
        return [o for o in self.options if o.name.lower() == text.lower()]


async def photos_for(files: list[str]) -> dict[str, PlacePhoto]:
    return {f: PlacePhoto(f"https://upload.wikimedia.org/x/{f.replace(' ', '_')}", "wikimedia",
                          "Someone · CC BY-SA 4.0 · Wikimedia Commons", f"https://commons.wikimedia.org/wiki/File:{f}")
            for f in files if "Lost" not in f}


async def pano_for(point: LatLng) -> Optional[str]:
    """A 360° image everywhere but at the south pole."""
    return None if point.lat == -90 else f"pano-{point.lat:.2f}"


async def summaries_for(qids: list[str]) -> dict[str, str]:
    return {q: f"About {q}." for q in qids if q != "Q2"}


def test_a_built_place_is_a_valid_round_with_its_photo_credit_summary_and_city(monkeypatch):
    client = StubClient({"Barcelona": [sight("Q1", "Sagrada Família"), sight("Q2", "Park Güell", "park", 40)]},
                        options=[LocationOption(place_id="osm_R347950", name="Barcelona",
                                                description="Barcelona, Catalonia, Spain", types=["city"])])

    docs, report = run(game_pool.build_pool([BCN], client, CONFIG, photos_for, summaries_for, pano_for))
    assert set(docs) == {"wd_Q1", "wd_Q2"} and report.places == {"Barcelona": 2}
    sagrada = repo._to_place("wd_Q1", docs["wd_Q1"])
    assert sagrada is not None
    assert (sagrada.name, sagrada.type, sagrada.category, sagrada.city, sagrada.country) == (
        "Sagrada Família", "Church", "worship", "Barcelona", "Spain")
    assert sagrada.photo_url.startswith("https://upload.wikimedia.org/") and "CC BY-SA" in (sagrada.photo_credit or "")
    assert sagrada.summary == "About Q1." and docs["wd_Q2"]["summary"] == "Park in Barcelona, Spain."
    assert sagrada.city_place_id == "osm_R347950" and sagrada.street_view_image_id == "pano-41.40"
    assert docs["wd_Q1"]["rand"] == game_pool.pool_rand("wd_Q1")
    beach = game_pool.pool_doc(sight("Q5", "Barceloneta, Barcelona", "beach"), "beach", BCN,
                               PlacePhoto("u", "wikimedia", "c", "cu"), "s", None, None)
    assert beach["name"] == "Barceloneta"


def test_a_place_is_kept_once_a_lost_photo_is_left_out_and_problems_are_reported():
    seville = next(c for c in CITIES if c.name == "Seville")
    lisbon = next(c for c in CITIES if c.name == "Lisbon")
    shared = sight("Q1", "Shared Sight")
    client = StubClient({"Barcelona": [shared, sight("Q3", "Lost Photo")], "Seville": [shared]},
                        failing=("Lisbon",))
    docs, report = run(game_pool.build_pool([BCN, seville, lisbon], client, CONFIG, photos_for, summaries_for,
                                            pano_for))
    assert set(docs) == {"wd_Q1"} and docs["wd_Q1"]["city"] == "Barcelona"
    assert report.places == {"Barcelona": 1, "Seville": 0}
    assert report.left_out["photo not on Commons or not free"] == 1
    assert report.failed_cities == ["Lisbon"] and report.unresolved_cities == ["Barcelona"]
    assert docs["wd_Q1"]["cityPlaceId"] is None


def test_a_city_resolves_by_its_name_in_its_country_and_a_known_id_needs_no_lookup():
    istanbul = next(c for c in CITIES if c.name == "Istanbul")
    client = StubClient({}, options=[
        LocationOption(place_id="osm_wrong", name="Istanbul", description="Istanbul, Ohio, United States", types=[]),
        LocationOption(place_id="osm_R223474", name="Istanbul", description="Istanbul, Türkiye", types=[]),
    ])
    assert run(game_pool.resolve_city_id(client, istanbul)) == "osm_R223474"
    paris = next(c for c in CITIES if c.name == "Paris")
    assert run(game_pool.resolve_city_id(client, paris)) == "osm_R71525" and client.autocompleted == ["Istanbul"]


# ---- the HTTP lookups ----


def test_commons_gives_the_direct_link_and_credit_and_skips_unfree_files():
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["iiurlwidth"] == str(game_pool.PHOTO_WIDTH)
        assert "Waypoint" in request.headers["user-agent"]
        return httpx.Response(200, json={"query": {
            "normalized": [{"from": "File:Sagrada_Familia.jpg", "to": "File:Sagrada Familia.jpg"}],
            "pages": [
                {"title": "File:Sagrada Familia.jpg", "imageinfo": [{
                    "thumburl": "https://upload.wikimedia.org/thumb/Sagrada.jpg/1280px-Sagrada.jpg",
                    "descriptionurl": "https://commons.wikimedia.org/wiki/File:Sagrada_Familia.jpg",
                    "extmetadata": {"Artist": {"value": "<a href='x'>C. Messier</a>"},
                                    "LicenseShortName": {"value": "CC BY-SA 4.0"}}}]},
                {"title": "File:Fair use.jpg", "imageinfo": [{
                    "thumburl": "https://upload.wikimedia.org/f.jpg",
                    "extmetadata": {"LicenseShortName": {"value": "Fair use"}}}]},
            ]}})

    async def go() -> dict[str, PlacePhoto]:
        async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as http:
            lookup = game_pool.commons_photos(http, "Waypoint test")
            return await lookup(["Sagrada_Familia.jpg", "Fair use.jpg"])

    found = run(go())
    assert list(found) == ["Sagrada_Familia.jpg"]
    photo = found["Sagrada_Familia.jpg"]
    assert photo.url.startswith("https://upload.wikimedia.org/")
    assert photo.credit == "C. Messier · CC BY-SA 4.0 · Wikimedia Commons"
    assert photo.credit_url == "https://commons.wikimedia.org/wiki/File:Sagrada_Familia.jpg"


async def fake_sleep(_: float) -> None:
    return None


def test_street_view_is_the_nearest_360_image(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.params["is_pano"] == "true" and request.url.params["access_token"] == "tok"
        west, south, east, north = map(float, request.url.params["bbox"].split(","))
        assert west < 2.17 < east and south < 41.40 < north and north - south < 0.002
        return httpx.Response(200, json={"data": [
            {"id": "corner", "is_pano": True, "computed_geometry": {"coordinates": [2.1705, 41.4004]}},  # 54 m
            {"id": "far", "is_pano": True, "computed_geometry": {"coordinates": [2.1704, 41.4002]}},
            {"id": "flat", "is_pano": False, "computed_geometry": {"coordinates": [2.17, 41.40]}},
            {"id": "near", "is_pano": True, "geometry": {"coordinates": [2.1701, 41.4001]}},
        ]})

    async def go(status: int = 200) -> Optional[str]:
        transport = httpx.MockTransport(handler if status == 200 else lambda r: httpx.Response(status))
        async with httpx.AsyncClient(transport=transport) as http:
            return await game_pool.mapillary_panoramas(http, "tok")(LatLng(41.40, 2.17))

    monkeypatch.setattr(game_pool.asyncio, "sleep", fake_sleep)

    assert run(go()) == "near"
    with pytest.raises(game_pool.StreetViewLookupFailed):  # not "no street view": the caller decides
        run(go(500))
    assert "Mapillary lookup failed" in caplog.text and "tok" not in caplog.text  # the URL holds the token


def test_only_places_with_a_street_view_get_in_and_the_next_famous_ones_fill_their_places():
    # The two most famous churches have no 360° view (at the south pole): the next ones fill the city's three churches.
    sights = [sight(f"Q{i}", f"Church {i}", fame=90 - i, lat=-90 if i < 2 else 41.40) for i in range(6)]
    docs, report = run(game_pool.build_pool([BCN], StubClient({"Barcelona": sights}), CONFIG, photos_for,
                                            summaries_for, pano_for, per_city=8, per_category=3))
    assert set(docs) == {"wd_Q2", "wd_Q3", "wd_Q4"} and all(d["streetViewImageId"] for d in docs.values())
    assert report.left_out["no 360° street view nearby"] == 2
    assert report.left_out["enough of that kind in the city"] == 1


def test_a_failed_street_view_lookup_is_reported_apart_from_having_none():
    async def flaky(point: LatLng) -> Optional[str]:
        raise game_pool.StreetViewLookupFailed("timeout")

    docs, report = run(game_pool.build_pool([BCN], StubClient({"Barcelona": [sight("Q1", "Church")]}), CONFIG,
                                            photos_for, summaries_for, flaky))
    assert docs == {} and report.left_out["street view lookup failed (run the city again)"] == 1


def test_refreshing_street_views_updates_places_and_deletes_those_without(emulator_db, monkeypatch):
    monkeypatch.setattr(repo, "GAME_PLACES", "gamePlaces_" + uuid.uuid4().hex[:10])
    game_pool.write_pool(emulator_db, {"a": {"name": "A", "lat": 1.0, "lng": 2.0, "streetViewImageId": "old"},
                                       "b": {"name": "B", "lat": 3.0, "lng": 4.0, "streetViewImageId": "old"}})
    game_pool.write_pool(emulator_db, {"c": {"name": "C", "lat": 5.0, "lng": 6.0, "streetViewImageId": "old"}})

    async def lookup(point: LatLng) -> Optional[str]:
        if point.lat == 5.0:
            raise game_pool.StreetViewLookupFailed("500")
        return "pano-a" if point.lat == 1.0 else None

    found, failed = run(game_pool.find_street_views(game_pool.read_pool(emulator_db), lookup))
    assert found == {"a": "pano-a", "b": None} and failed == {"c"}
    assert game_pool.refresh_street_views(emulator_db, found) == (1, 1)
    pool = game_pool.read_pool(emulator_db)
    assert pool["a"]["streetViewImageId"] == "pano-a" and "b" not in pool
    assert pool["c"]["streetViewImageId"] == "old"  # Mapillary didn't answer: not a reason to drop it


# ---- writing, on the Firestore emulator ----


def test_writing_replaces_places_and_prune_removes_the_rest(emulator_db, monkeypatch):
    monkeypatch.setattr(repo, "GAME_PLACES", "gamePlaces_" + uuid.uuid4().hex[:10])
    client = StubClient({"Barcelona": [sight("Q1", "Sagrada Família"), sight("Q2", "Casa Batlló", "landmark")]})
    docs, _ = run(game_pool.build_pool([BCN], client, CONFIG, photos_for, summaries_for, pano_for))
    emulator_db.collection(repo.GAME_PLACES).document("wd_old").set({"name": "Gone"})

    assert game_pool.write_pool(emulator_db, docs) == (2, 0)
    assert {p.id for p in repo.random_places(emulator_db, 0.0, 10)} == {"wd_Q1", "wd_Q2"}  # "Gone" isn't valid
    assert repo.random_places(emulator_db, 0.0, 10, country="Spain")  # the country draw finds them too

    assert game_pool.write_pool(emulator_db, {"wd_Q1": docs["wd_Q1"]}, prune=True) == (1, 2)
    ids = [s.id for s in emulator_db.collection(repo.GAME_PLACES).stream()]
    assert ids == ["wd_Q1"]
    json.dumps(docs, ensure_ascii=False)  # what --out saves
