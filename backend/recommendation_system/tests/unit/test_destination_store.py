import asyncio
import json
from pathlib import Path

import httpx
import pytest

from recommendation_system.domain import LatLng, Place
from recommendation_system.places import OpenDataPlacesClient
from recommendation_system.places.destinations import (
    US_BOXES,
    DestinationDataset,
    DestinationStore,
    decode_stored,
    read_bundled,
    scan_united_states,
)


def place(qid, name, lat, lng, kind="city", links=100, pop=500_000, description="city in the United States"):
    return Place(id=f"wd_{qid}", name=name, location=LatLng(lat, lng), types=(kind,), primary_type=kind,
                 summary=description, wikidata=qid, notability=links, population=pop, country_code="us")


def dataset():
    return DestinationDataset("us", "2026-11-02", US_BOXES, [
        place("Q1", "Albuquerque", 35.0844, -106.6504, links=138, pop=560_000),
        place("Q2", "Oklahoma City", 35.4676, -97.5164, links=130, pop=700_000),
        place("Q3", "Carlsbad Caverns National Park", 32.1479, -104.5567, "national_park", 51, None,
              "national park in New Mexico"),
    ])


def test_the_dataset_survives_being_stored_and_read_back():
    original = dataset()
    again = DestinationDataset.from_bytes(original.to_bytes())
    assert [(p.wikidata, p.name, p.primary_type, p.notability, p.population, p.summary) for p in again.places] == \
           [(p.wikidata, p.name, p.primary_type, p.notability, p.population, p.summary) for p in original.places]
    assert again.places[0].location == LatLng(35.0844, -106.6504) and again.places[0].id == "wd_Q1"
    assert again.country == "us" and again.boxes == US_BOXES
    assert len(original.to_bytes()) < len(json.dumps(original.to_dict()))  # compressed


def test_it_covers_the_united_states_and_nowhere_else():
    data = dataset()
    assert data.covers(LatLng(35.0, -102.3)) and data.covers(LatLng(61.2, -149.9)) and data.covers(LatLng(21.3, -157.8))
    assert not data.covers(LatLng(45.4, 6.9)) and not data.covers(LatLng(51.5, -0.1))


def test_near_returns_the_places_in_the_circle_most_famous_first_as_copies():
    data = dataset()
    found = data.near(LatLng(35.0, -102.3), 400)  # Albuquerque 375 km away, Carlsbad Caverns 340, Oklahoma City 440
    assert [p.name for p in found] == ["Albuquerque", "Carlsbad Caverns National Park"]
    wide = data.near(LatLng(35.0, -102.3), 700)
    assert [p.name for p in wide] == ["Albuquerque", "Oklahoma City", "Carlsbad Caverns National Park"]
    wide[0].name = "changed"
    assert data.places[0].name == "Albuquerque"  # callers can't change the shared list


def document(data=None):
    return (data or dataset()).to_firestore()


def test_a_stored_document_is_decoded_or_ignored():
    assert decode_stored(document()).places[0].name == "Albuquerque"
    assert decode_stored(None) is None and decode_stored({}) is None
    assert decode_stored({"payload": b"not gzip"}) is None


def test_many_trips_asking_at_once_cost_one_firestore_read(tmp_path):
    reads = []
    def read():
        reads.append(1)
        return document()
    store = DestinationStore(read_stored=read, bundled=tmp_path / "none.json")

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
    store = DestinationStore(read_stored=lambda: document(), ttl_s=86_400, bundled=tmp_path / "none.json")
    asyncio.run(store.get())
    now[0] += 86_000
    asyncio.run(store.get())
    assert store.stored_reads == 1
    now[0] += 500
    asyncio.run(store.get())
    assert store.stored_reads == 2


def test_when_firestore_fails_the_bundled_copy_serves_and_it_asks_again_soon(tmp_path, monkeypatch):
    bundled = tmp_path / "destinations_us.json"
    bundled.write_text(json.dumps(dataset().to_dict()), encoding="utf-8")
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
    store = DestinationStore(read_stored=lambda: None, bundled=tmp_path / "missing.json")
    assert asyncio.run(store.get()) is None


class FakeWikimedia:
    def __init__(self):
        self.calls = 0
        self.request_count = 0

    async def destinations(self, center, radius_km):
        self.calls += 1
        return [place("Q9", "Lyon", 45.76, 4.84)]


def client_with(store):
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    client = OpenDataPlacesClient(http=http, owns_http=False, destinations=store)
    client.wikimedia = FakeWikimedia()
    return client


def test_a_search_in_the_united_states_is_answered_from_the_list_without_any_request(tmp_path):
    client = client_with(DestinationStore(read_stored=lambda: document(), bundled=tmp_path / "none.json"))
    found = asyncio.run(client.search_destinations(LatLng(35.0, -102.3), 450))
    assert "Albuquerque" in [p.name for p in found]
    assert client.wikimedia.calls == 0 and client.request_count == 0


def test_a_search_elsewhere_still_runs_the_live_query(tmp_path):
    client = client_with(DestinationStore(read_stored=lambda: document(), bundled=tmp_path / "none.json"))
    found = asyncio.run(client.search_destinations(LatLng(45.4, 6.9), 300))
    assert [p.name for p in found] == ["Lyon"] and client.wikimedia.calls == 1


# ---- the scan -----------------------------------------------------------------------------------------------------


def row(qid, label, sl, lat, lng, description, pop=None):
    out = {"item": {"value": f"http://www.wikidata.org/entity/{qid}"}, "itemLabel": {"value": label},
           "sl": {"value": str(sl)}, "lat": {"value": str(lat)}, "lng": {"value": str(lng)},
           "itemDescription": {"value": description}}
    if pop:
        out["pop"] = {"value": str(pop)}
    return out


def answers(by_marker):
    def handler(request):
        query = request.url.params["query"]
        for marker, rows in by_marker.items():
            if marker in query:
                return httpx.Response(200, json={"results": {"bindings": rows}})
        return httpx.Response(200, json={"results": {"bindings": []}})
    return handler


SCAN_ROWS = {
    "P1082": [row("Q1", "Albuquerque", 138, 35.08, -106.65, "city in New Mexico", pop=560000),
              row("Q2", "Bernalillo County", 59, 35.0, -106.6, "county in New Mexico", pop=670000)],
    "VALUES ?type": [row("Q3", "Carlsbad Caverns National Park", 51, 32.15, -104.56, "national park in New Mexico")],
    "P1435": [row("Q3", "Carlsbad Caverns National Park", 51, 32.15, -104.56, "national park in New Mexico"),
              row("Q4", "Statue of Liberty", 120, 40.69, -74.04, "statue in New York Harbor")],
}


def scan(handler, **kwargs):
    from recommendation_system.config import get_recommender_config
    slept = []
    async def sleep(seconds):
        slept.append(seconds)
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    data = asyncio.run(scan_united_states(http, "agent", get_recommender_config(), log=lambda _: None, sleep=sleep,
                                          **kwargs))
    return data, slept


def test_the_scan_makes_three_country_wide_queries_and_builds_the_list():
    requests = []
    base = answers(SCAN_ROWS)
    def handler(request):
        requests.append(request.url.params["query"])
        return base(request)
    data, slept = scan(handler)
    assert len(requests) == 3 and all("wd:Q30" in q for q in requests)  # scoped to the United States, no circles
    assert {p.name for p in data.places} == {"Albuquerque", "Carlsbad Caverns National Park", "Statue of Liberty"}
    assert [p.name for p in data.places][0] == "Albuquerque"  # most famous first
    assert "Bernalillo County" not in {p.name for p in data.places}  # a county is not a place to go
    assert len(data.places) == 3  # the park found by two queries is listed once
    assert {p.country_code for p in data.places} == {"us"} and data.country == "us"
    assert slept == [5.0, 5.0]  # politely spaced


def test_a_throttled_query_is_tried_again_after_a_wait_and_then_succeeds():
    seen = {"n": 0}
    base = answers(SCAN_ROWS)
    def handler(request):
        seen["n"] += 1
        return httpx.Response(429, text="slow down") if seen["n"] == 1 else base(request)
    data, slept = scan(handler)
    assert len(data.places) == 3 and 15.0 in slept  # waited 15 s after the first answer


def test_a_query_that_never_succeeds_fails_the_scan_rather_than_storing_half_a_list():
    with pytest.raises(RuntimeError, match="cities"):
        scan(lambda request: httpx.Response(504, text="timeout"), backoff_s=(0.0, 0.0))


# ---- the list kept in the repository ------------------------------------------------------------------------------


BUNDLED_FILE = Path(__file__).resolve().parents[2] / "data" / "destinations_us.json"


@pytest.mark.skipif(not BUNDLED_FILE.exists(), reason="scripts/refresh_destinations.py hasn't been run")
def test_the_bundled_list_is_usable():
    data = read_bundled()
    assert data is not None and data.country == "us" and len(data.places) > 100
    names = {p.name for p in data.places}
    assert {"Albuquerque", "Oklahoma City", "Denver"} <= names  # real cities across the country
    assert any(p.primary_type == "national_park" for p in data.places)
    assert all(p.notability >= (30 if p.primary_type != "city" else 40) for p in data.places)  # nothing under the fame bar
    assert sum(p.primary_type == "national_park" for p in data.places) >= 35  # most of the national parks
    assert all(p.primary_type != "city" or (p.population or 0) >= 50_000 for p in data.places)
    from recommendation_system.config import get_recommender_config
    from recommendation_system.places.wikimedia import is_region
    words = get_recommender_config().road_trip.round_trip.exclude_descriptions
    assert not [p.name for p in data.places if is_region((p.summary or "").lower(), words)]  # no counties or states
    assert {"Denver", "Indianapolis", "San Francisco"} <= names  # "consolidated city-county" is still a city
