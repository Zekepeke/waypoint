import asyncio
import json
from pathlib import Path
from urllib.parse import parse_qs

import httpx
import pytest

from recommendation_system.domain import LatLng, Place
from recommendation_system.places import OpenDataPlacesClient
from recommendation_system.places.destination_scan import scan_world
from recommendation_system.places.destinations import (
    PART_BYTES,
    DestinationDataset,
    DestinationStore,
    decode_stored,
    join_stored,
    read_bundled,
)


def place(qid, name, lat, lng, kind="city", links=100, pop=500_000, description="city in the United States",
          tier="medium", score=60.0, extent=14.0, reason="City", country="us"):
    return Place(id=f"wd_{qid}", name=name, location=LatLng(lat, lng), types=(kind,), primary_type=kind,
                 summary=description, wikidata=qid, notability=links, population=pop, country_code=country,
                 tier=tier, worth_score=score, extent_km=extent, worth_reason=reason)


def dataset():
    return DestinationDataset("2026-11-04", [
        place("Q1", "Albuquerque", 35.0844, -106.6504, links=138, pop=560_000, score=62.5),
        place("Q2", "Oklahoma City", 35.4676, -97.5164, links=130, pop=700_000, score=58.0),
        place("Q3", "Carlsbad Caverns National Park", 32.1479, -104.5567, "national_park", 51, None,
              "national park in New Mexico", tier="sight", score=64.0, extent=3.0, reason="National park"),
        place("Q4", "Lyon", 45.76, 4.84, links=200, pop=520_000, description="city in France", score=70.0,
              country="fr"),
    ])


def test_the_dataset_survives_being_stored_and_read_back_with_its_ratings():
    original = dataset()
    again = DestinationDataset.from_bytes(original.to_bytes())

    def fields(p):
        return (p.wikidata, p.name, p.primary_type, p.notability, p.population, p.summary, p.country_code, p.tier,
                p.worth_score, p.extent_km, p.worth_reason)
    assert [fields(p) for p in again.places] == [fields(p) for p in original.places]
    assert again.places[0].location == LatLng(35.0844, -106.6504) and again.places[0].id == "wd_Q1"
    assert again.cells == original.cells
    assert len(original.to_bytes()) < len(json.dumps(original.to_dict()))  # compressed


def test_it_covers_the_land_around_its_places_anywhere_in_the_world_and_not_the_open_ocean():
    data = dataset()
    assert data.covers(LatLng(35.0, -102.3)) is False  # 4 degrees from anything listed
    assert data.covers(LatLng(35.5, -106.0)) and data.covers(LatLng(45.4, 6.9))  # near Albuquerque; near Lyon
    assert not data.covers(LatLng(0.0, -150.0))  # mid-Pacific


def test_coverage_wraps_around_the_date_line():
    data = DestinationDataset("2026-11-04", [place("Q5", "Suva", -18.14, 178.44, country="fj")])
    assert data.covers(LatLng(-18.0, -179.5))  # across the line from Fiji


def test_near_returns_the_places_in_the_circle_best_rated_first_as_copies():
    data = dataset()
    found = data.near(LatLng(35.0, -102.3), 400)  # Albuquerque 375 km away, Carlsbad Caverns 340, Oklahoma City 440
    assert [p.name for p in found] == ["Carlsbad Caverns National Park", "Albuquerque"]
    wide = data.near(LatLng(35.0, -102.3), 700)
    assert [p.name for p in wide] == ["Carlsbad Caverns National Park", "Albuquerque", "Oklahoma City"]
    wide[0].name = "changed"
    assert data.places[2].name == "Carlsbad Caverns National Park"  # callers can't change the shared list


def stored(data=None):
    """The documents as Firestore would hold them: the index, and the parts by number."""
    index, parts = (data or dataset()).to_firestore()
    return index, {p["index"]: p for p in parts}


def document(data=None):
    index, parts = stored(data)
    return join_stored(index, parts.get)


def test_a_list_too_big_for_one_document_is_stored_in_parts_and_put_back_together(monkeypatch):
    monkeypatch.setattr("recommendation_system.places.destinations.PART_BYTES", 2_000)
    big = DestinationDataset("2026-11-04", [
        place(f"Q{i}", f"Place {i}", (i % 170) - 85, (i * 7 % 360) - 180, score=i % 100) for i in range(2_000)])
    index, parts = stored(big)
    assert index["parts"] == len(parts) > 1 and all(len(p["payload"]) <= 2_000 for p in parts.values())
    assert len(decode_stored(join_stored(index, parts.get)).places) == 2_000
    assert PART_BYTES < 1_048_576  # what Firestore holds in a document


def test_a_missing_part_or_index_means_no_stored_list():
    index, parts = stored()
    assert join_stored(None, parts.get) is None
    assert join_stored(index, lambda i: None) is None
    assert join_stored({**index, "format": 1}, parts.get) is None  # the old US-only document


def test_a_stored_document_is_decoded_or_ignored():
    assert decode_stored(document()).places[0].name == "Albuquerque"
    assert decode_stored(None) is None and decode_stored({}) is None
    assert decode_stored({"payload": b"not gzip"}) is None


def test_many_trips_asking_at_once_cost_one_load(tmp_path):
    reads = []

    def read():
        reads.append(1)
        return document()
    store = DestinationStore(read_stored=read, bundled=tmp_path / "none.json.gz")

    async def ask():
        return await asyncio.gather(*(store.get() for _ in range(40)))
    results = asyncio.run(ask())
    assert all(r is results[0] and r is not None for r in results)
    assert len(reads) == 1 and store.stored_reads == 1
    asyncio.run(ask())  # later trips, same day: still no read
    assert store.stored_reads == 1


def test_it_reads_again_only_after_the_day_is_up(tmp_path, monkeypatch):
    now = [1000.0]
    monkeypatch.setattr("recommendation_system.places.destinations.time.monotonic", lambda: now[0])
    store = DestinationStore(read_stored=lambda: document(), ttl_s=86_400, bundled=tmp_path / "none.json.gz")
    asyncio.run(store.get())
    now[0] += 86_000
    asyncio.run(store.get())
    assert store.stored_reads == 1
    now[0] += 500
    asyncio.run(store.get())
    assert store.stored_reads == 2


def test_when_firestore_fails_the_bundled_copy_serves_and_it_asks_again_soon(tmp_path, monkeypatch):
    bundled = tmp_path / "destinations.json.gz"
    bundled.write_bytes(dataset().to_bytes())
    now = [0.0]
    monkeypatch.setattr("recommendation_system.places.destinations.time.monotonic", lambda: now[0])

    def down():
        raise RuntimeError("Firestore is down")
    store = DestinationStore(read_stored=down, retry_s=300, bundled=bundled)
    assert asyncio.run(store.get()).places[0].name == "Albuquerque"
    now[0] += 100
    asyncio.run(store.get())
    assert store.stored_reads == 1  # not hammered while it is down
    now[0] += 250
    asyncio.run(store.get())
    assert store.stored_reads == 2  # tried again after five minutes


def test_with_nothing_stored_or_bundled_there_is_no_list_and_the_live_query_runs(tmp_path):
    store = DestinationStore(read_stored=lambda: None, bundled=tmp_path / "missing.json.gz")
    assert asyncio.run(store.get()) is None


class FakeWikimedia:
    def __init__(self):
        self.calls = 0
        self.request_count = 0

    async def destinations(self, center, radius_km):
        self.calls += 1
        return [place("Q9", "Honolulu", 21.3, -157.8)]


def client_with(store):
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    client = OpenDataPlacesClient(http=http, owns_http=False, destinations=store)
    client.wikimedia = FakeWikimedia()
    return client


def test_a_search_anywhere_the_list_covers_is_answered_without_any_request(tmp_path):
    client = client_with(DestinationStore(read_stored=lambda: document(), bundled=tmp_path / "none.json.gz"))
    found = asyncio.run(client.search_destinations(LatLng(35.5, -106.0), 450))
    assert "Albuquerque" in [p.name for p in found]
    assert [p.name for p in asyncio.run(client.search_destinations(LatLng(45.4, 5.5), 300))] == ["Lyon"]  # France too
    assert client.wikimedia.calls == 0 and client.request_count == 0
    assert asyncio.run(client.stored_destinations_cover(LatLng(35.5, -106.0), LatLng(45.4, 5.5)))


def test_a_search_where_the_list_has_nothing_near_still_runs_the_live_query(tmp_path):
    client = client_with(DestinationStore(read_stored=lambda: document(), bundled=tmp_path / "none.json.gz"))
    found = asyncio.run(client.search_destinations(LatLng(0.0, -150.0), 300))
    assert [p.name for p in found] == ["Honolulu"] and client.wikimedia.calls == 1


# ---- the scan -----------------------------------------------------------------------------------------------------


def row(qid, label=None, sl=None, lat=None, lng=None, description=None, pop=None, country="us", **extra):
    out = {"item": {"value": f"http://www.wikidata.org/entity/{qid}"}}
    if label:
        out |= {"label": {"value": label}, "sl": {"value": str(sl)}, "coord": {"value": f"POINT({lng} {lat})"},
                "country": {"value": country.upper()}}
    if description:
        out["desc"] = {"value": description}
    if pop:
        out["pop"] = {"value": f"{pop}.0"}
    for key, value in extra.items():
        out[key] = {"value": value}
    return out


ENTITY = "http://www.wikidata.org/entity/"
SCAN_ROWS = {
    "wdt:P1082 ?p": [row("Q34804", "Albuquerque", 138, 35.08, -106.65, "city in New Mexico", pop=560000),
                     row("Q5", "Bernalillo County", 59, 35.0, -106.6, "county in New Mexico", pop=670000),
                     row("Q6", "Moab", 53, 38.57, -109.55, "city in Utah", pop=5400),
                     row("Q7", "Plainville", 45, 39.0, -99.3, "city in Kansas", pop=8000)],
    "VALUES ?type": [row("Q8", "Arches National Park", 60, 38.68, -109.57, "national park in Utah",
                         type=f"{ENTITY}Q46169")],
    "Q130003": [],
    "P1435 ?her": [],
    "VALUES ?tc": [],
    "wdt:P36": [],
    "schema:name ?title": [row("Q34804", title="Albuquerque"), row("Q6", title="Moab"), row("Q8", title="Arches")],
}
GUIDES = {"Albuquerque": 30_000, "Moab": 17_000, "Arches": 12_000}


def handler_for(by_marker, queries=None, guides=GUIDES):
    def handler(request):
        if request.url.host == "en.wikivoyage.org":
            titles = parse_qs(request.content.decode())["titles"][0].split("|")
            return httpx.Response(200, json={"query": {"pages": [{"title": t, "length": guides.get(t, 0)}
                                                                 for t in titles]}})
        query = request.url.params["query"]
        if queries is not None:
            queries.append(query)
        for marker, rows in by_marker.items():
            if marker in query:
                return httpx.Response(200, json={"results": {"bindings": rows}})
        return httpx.Response(200, json={"results": {"bindings": []}})
    return handler


def scan(handler, **kwargs):
    from recommendation_system.config import get_recommender_config
    slept = []

    async def sleep(seconds):
        slept.append(seconds)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    data = asyncio.run(scan_world(http, "agent", get_recommender_config(), log=lambda _: None, sleep=sleep, **kwargs))
    return data, slept


def test_the_scan_makes_worldwide_queries_and_rates_what_it_finds():
    queries = []
    data, slept = scan(handler_for(SCAN_ROWS, queries))
    assert not any("wdt:P17 wd:" in q for q in queries)  # worldwide, not a country at a time
    wikivoyage = {site for q in queries for site in __import__("re").findall(r"https://(\w+)\.wikivoyage\.org", q)}
    assert wikivoyage == {"en"}  # English only, as the site is
    by_name = {p.name: p for p in data.places}
    assert set(by_name) == {"Albuquerque", "Moab", "Arches National Park"}
    assert by_name["Albuquerque"].tier == "medium" and by_name["Moab"].tier == "town"
    assert by_name["Moab"].worth_reason == "Gateway to Arches National Park"
    assert "Bernalillo County" not in by_name and "Plainville" not in by_name  # a county; a town with nothing to go for
    assert all(p.worth_score is not None for p in data.places) and by_name["Albuquerque"].country_code == "us"
    assert slept and all(s == 10.0 for s in slept[:len(queries) - 1])  # politely spaced


def test_the_english_wikivoyage_guides_feed_the_score():
    data, _ = scan(handler_for(SCAN_ROWS))
    short, _ = scan(handler_for(SCAN_ROWS, guides={}))
    score = {p.name: p.worth_score for p in data.places}
    without = {p.name: p.worth_score for p in short.places}
    assert score["Albuquerque"] > without["Albuquerque"]


def test_a_throttled_query_is_tried_again_after_a_wait_and_then_succeeds():
    seen = {"n": 0}
    base = handler_for(SCAN_ROWS)

    def handler(request):
        seen["n"] += 1
        return httpx.Response(429, text="slow down") if seen["n"] == 1 else base(request)
    data, slept = scan(handler)
    assert len(data.places) == 3 and 30.0 in slept  # waited 30 s after the first answer


def test_a_query_that_never_succeeds_fails_the_scan_rather_than_storing_half_a_list():
    with pytest.raises(RuntimeError, match="settlements"):
        scan(lambda request: httpx.Response(504, text="timeout"), backoff_s=(0.0, 0.0))


# ---- the list kept in the repository ------------------------------------------------------------------------------


BUNDLED_FILE = Path(__file__).resolve().parents[2] / "data" / "destinations.json.gz"


@pytest.mark.skipif(not BUNDLED_FILE.exists(), reason="scripts/refresh_destinations.py hasn't been run")
def test_the_bundled_list_is_usable_worldwide():
    data = read_bundled()
    assert data is not None and len(data.places) > 3000
    names = {p.name for p in data.places}
    by_name = {p.name: p for p in data.places}
    # major cities around the world, smaller places known for tourism, and national parks
    assert {"Paris", "Tokyo", "New York City", "Los Angeles", "London", "Rome", "Sydney", "Mexico City"} <= names
    assert {"Albuquerque", "Denver", "Florence", "Kyoto", "Bruges"} <= names
    assert {"Hallstatt", "Zermatt", "Aspen", "Sedona", "Moab", "Key West"} <= names
    assert {"Yosemite National Park", "Grand Canyon National Park"} <= names
    assert by_name["Los Angeles"].tier == "major" and by_name["Los Angeles"].extent_km >= 40
    # suburbs are part of their city, and ordinary places aren't trips of their own
    assert not {"Irving", "Garland", "Mesa", "Arlington"} & {p.name for p in data.places if p.country_code == "us"}
    assert all(p.tier in ("major", "medium", "small", "town", "sight") for p in data.places)
    assert all(0 <= (p.worth_score or 0) <= 100 and p.worth_reason for p in data.places)
    from recommendation_system.config import get_recommender_config
    from recommendation_system.places.wikimedia import is_region
    words = get_recommender_config().road_trip.round_trip.exclude_descriptions
    assert not [p.name for p in data.places if is_region((p.summary or "").lower(), words)]  # no counties or states
    assert data.covers(LatLng(48.85, 2.35)) and data.covers(LatLng(35.68, 139.69)) and data.covers(LatLng(-33.9, 151.2))
