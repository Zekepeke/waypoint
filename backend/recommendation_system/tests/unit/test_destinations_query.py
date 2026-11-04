import asyncio
import re

import httpx
import pytest

from app.errors import PlacesUnavailable
from recommendation_system.domain import LatLng
from recommendation_system.places.wikimedia import WikimediaClient


def row(qid, label, sl, lat, lng, description=None, pop=None):
    out = {"item": {"value": f"http://www.wikidata.org/entity/{qid}"}, "itemLabel": {"value": label},
           "sl": {"value": str(sl)}, "lat": {"value": str(lat)}, "lng": {"value": str(lng)}}
    if description:
        out["itemDescription"] = {"value": description}
    if pop:
        out["pop"] = {"value": str(pop)}
    return out


TOWNS = [
    row("Q1", "Albuquerque", 138, 35.08, -106.65, "city in New Mexico, United States", pop=560000),
    row("Q2", "Bernalillo County", 59, 35.0, -106.6, "county in New Mexico, United States", pop=670000),
    row("Q3", "Texas", 300, 31.0, -100.0, "state of the United States of America", pop=29000000),
]
PARKS = [row("Q4", "Carlsbad Caverns National Park", 51, 32.15, -104.56, "national park in New Mexico, United States")]


def client(handler):
    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    from recommendation_system.config import get_recommender_config
    return WikimediaClient(http, get_recommender_config(), "test-agent", retry_delay_s=0)


def answer(rows):
    return httpx.Response(200, json={"results": {"bindings": rows}})


def radius_of(request: httpx.Request) -> int:
    return int(re.search(r'wikibase:radius "(\d+)"', request.url.params["query"]).group(1))


def test_towns_and_parks_come_back_most_famous_first_without_regions():
    def handler(request):
        return answer(TOWNS if "P1082" in request.url.params["query"] else PARKS)
    wiki = client(handler)
    places = asyncio.run(wiki.destinations(LatLng(34.0, -104.0), 300))
    assert [p.name for p in places] == ["Albuquerque", "Carlsbad Caverns National Park"]  # no county, no state
    assert [p.primary_type for p in places] == ["city", "national_park"]
    assert places[0].wikidata == "Q1" and places[0].notability == 138
    assert wiki.request_count == 2  # one query for towns, one for parks


def test_the_search_asks_for_famous_big_places_only():
    seen = []
    def handler(request):
        seen.append(request.url.params["query"])
        return answer([])
    asyncio.run(client(handler).destinations(LatLng(34.0, -104.0), 300))
    towns = next(q for q in seen if "P1082" in q)
    assert "?pop >= 50000" in towns and "?sl >= 40" in towns


def test_a_dense_area_that_times_out_is_searched_again_over_a_smaller_radius():
    radii = []
    def handler(request):
        radii.append(radius_of(request))
        if radius_of(request) > 250:
            raise httpx.ReadTimeout("slow", request=request)
        return answer(TOWNS if "P1082" in request.url.params["query"] else PARKS)
    wiki = client(handler)
    places = asyncio.run(wiki.destinations(LatLng(45.4, 6.9), 400))
    assert sorted(set(radii)) == [200, 400]  # the whole radius twice over (towns, parks), then half of it
    assert [p.name for p in places] == ["Albuquerque", "Carlsbad Caverns National Park"]


def test_parks_failing_alone_still_returns_the_towns():
    def handler(request):
        if "P1082" not in request.url.params["query"]:
            return httpx.Response(504, text="upstream request timeout")
        return answer(TOWNS)
    places = asyncio.run(client(handler).destinations(LatLng(34.0, -104.0), 300))
    assert [p.name for p in places] == ["Albuquerque"]


def test_a_search_that_never_answers_is_unavailable_so_the_trip_keeps_the_same_road():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)
    with pytest.raises(PlacesUnavailable):
        asyncio.run(client(handler).destinations(LatLng(45.4, 6.9), 400))


def test_a_throttled_answer_is_tried_once_more():
    calls = {"n": 0}
    def handler(request):
        calls["n"] += 1
        if calls["n"] == 1:
            return httpx.Response(403, text="robot policy")
        return answer(TOWNS if "P1082" in request.url.params["query"] else PARKS)
    places = asyncio.run(client(handler).destinations(LatLng(34.0, -104.0), 300))
    assert places and calls["n"] >= 3


@pytest.mark.parametrize("description,region", [
    ("county in New Mexico, United States", True),
    ("state of the United States of America", True),
    ("French department", True),
    ("region of Italy", True),
    ("autonomous community of Spain", True),
    ("federal state of Germany", True),
    ("capital city of Colorado", False),
    ("city in the department of Isère", False),
    ("city and county seat in New Mexico", False),
    ("national park in Colorado, United States", False),
    ("municipality in Hesse, Germany", False),
    ("consolidated city-county and capital of the U.S. state of Colorado", False),  # Denver
    ("consolidated city-county in Indiana, United States", False),
    ("city and county in California", False),
    ("U.S. state", True),
])
def test_regions_are_told_from_places_by_what_the_description_calls_them(description, region):
    from recommendation_system.config import get_recommender_config
    from recommendation_system.places.wikimedia import is_region
    words = get_recommender_config().road_trip.round_trip.exclude_descriptions
    assert is_region(description.lower(), words) is region
