"""What each planned place is (places/details.py): Wikidata/Wikipedia against httpx.MockTransport, and the
paragraph built from OSM data for places without an article."""

import asyncio
from datetime import datetime, timezone

import httpx

from recommendation_system.places import details
from recommendation_system.places.details import WikiDetailsClient, describe, fill_plan_details, type_words
from recommendation_system.schemas import Activity, Day, LatLngOut, Recommendation

SAGRADA = "Q48435"
SPARQL_ROWS = {"results": {"bindings": [{
    "item": {"value": f"http://www.wikidata.org/entity/{SAGRADA}"},
    "site": {"value": "https://sagradafamilia.org/"},
}]}}
ENTITIES = {"entities": {SAGRADA: {
    "sitelinks": {"enwiki": {"title": "Sagrada Família"}},
    "descriptions": {"en": {"value": "basilica under construction since 1882 in Barcelona, Spain"}},
}}}
EXTRACT = "Sagrada Família is a Catholic church in the Eixample district of Barcelona."


def _handler(calls: list[str]):
    def handle(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "query.wikidata.org":
            return httpx.Response(200, json=SPARQL_ROWS)
        if request.url.host == "www.wikidata.org":
            assert request.url.params["ids"] == SAGRADA
            return httpx.Response(200, json=ENTITIES)
        assert request.url.params["titles"] == "Sagrada Família"
        return httpx.Response(200, json={"query": {"pages": [{"title": "Sagrada Família", "extract": EXTRACT}]}})
    return handle


def _client(calls: list[str]) -> WikiDetailsClient:
    return WikiDetailsClient(httpx.AsyncClient(transport=httpx.MockTransport(_handler(calls))), "test")


def _rec(place_id: str, name: str, status: str, **kw) -> Recommendation:
    return Recommendation(place_id=place_id, name=name, location=LatLngOut(lat=41.4, lng=2.17), category="landmark",
                          score=3.0, score_breakdown={}, reasons=[], status=status, rank=1, segment="stop:0",
                          fetched_at=datetime.now(timezone.utc), **kw)


def setup_function() -> None:
    details._cache.clear()


def test_fetch_gets_article_lead_website_and_link_then_caches() -> None:
    calls: list[str] = []
    found = asyncio.run(_client(calls).fetch([SAGRADA, "not-a-qid"]))
    info = found[SAGRADA]
    assert info.about == EXTRACT
    assert info.website == "https://sagradafamilia.org/"
    assert info.wikipedia_url == "https://en.wikipedia.org/wiki/Sagrada_Fam%C3%ADlia"
    assert info.description.startswith("basilica")
    assert "not-a-qid" not in found

    asyncio.run(_client(calls).fetch([SAGRADA]))
    assert len(calls) == 3  # the second plan reused the first one's lookup


def test_fetch_failure_returns_nothing_and_is_not_cached() -> None:
    def down(request: httpx.Request) -> httpx.Response:
        return httpx.Response(503)
    client = WikiDetailsClient(httpx.AsyncClient(transport=httpx.MockTransport(down)), "test")
    assert asyncio.run(client.fetch([SAGRADA]))[SAGRADA].about is None
    assert details._cache.get(SAGRADA) is None


def test_a_slow_query_service_leaves_out_only_websites_and_is_asked_again() -> None:
    def no_sparql(request: httpx.Request) -> httpx.Response:
        if request.url.host == "query.wikidata.org":
            raise httpx.ReadTimeout("overloaded")
        return _handler([])(request)
    client = WikiDetailsClient(httpx.AsyncClient(transport=httpx.MockTransport(no_sparql)), "test")
    info = asyncio.run(client.fetch([SAGRADA]))[SAGRADA]
    assert info.about == EXTRACT and info.description.startswith("basilica")
    assert info.website is None
    assert details._cache.get(SAGRADA) is None  # asked again next time, websites included


def test_failed_article_leads_are_not_cached() -> None:
    def no_extracts(request: httpx.Request) -> httpx.Response:
        if request.url.host == "en.wikipedia.org":
            raise httpx.ReadTimeout("slow")
        return _handler([])(request)
    client = WikiDetailsClient(httpx.AsyncClient(transport=httpx.MockTransport(no_extracts)), "test")
    info = asyncio.run(client.fetch([SAGRADA]))[SAGRADA]
    assert info.about is None and info.website == "https://sagradafamilia.org/"
    assert details._cache.get(SAGRADA) is None  # its lead is asked for again next time


def test_describe_builds_a_paragraph_from_osm_data() -> None:
    assert describe("Bar Pinotxo", "catalan_restaurant", ("catalan_restaurant", "tapas_restaurant", "restaurant"),
                    "Barcelona", None) == "A Catalan restaurant in Barcelona. Also serves tapas dishes."
    assert describe("X", "museum", ("museum",), None, "small museum of chocolate") == "Small museum of chocolate."
    assert describe("St. Peter's", "church", (), "Rome", None, ("the Pietà",)) == \
        "A church in Rome. A visit here includes the Pietà."
    assert type_words("tourist_attraction") == "landmark"
    assert type_words("amenity.restaurant") is None


def test_fill_plan_details_covers_activities_and_suggestions_not_dropped_places() -> None:
    calls: list[str] = []
    sagrada = _rec(f"wd_{SAGRADA}", "Sagrada Família", "scheduled", wikidata=SAGRADA, types=["church"],
                   primary_type="church", town="Barcelona", address="Carrer de Mallorca 401")
    cafe = _rec("osm_N1", "Cafe X", "suggested", types=["cafe"], primary_type="cafe", town="Barcelona",
                website="https://cafe.example")
    dropped = _rec("osm_N2", "Elsewhere", "below_threshold", primary_type="cafe")
    act = Activity(place_id=sagrada.place_id, name=sagrada.name, category="landmark", start_time="09:00",
                   end_time="10:00")
    day = Day(date="2026-11-01", day_index=0, kind="explore", stop_name="Barcelona", activities=[act])

    asyncio.run(fill_plan_details([day], [sagrada, cafe, dropped], _client(calls)))

    assert act.about == EXTRACT and act.website == "https://sagradafamilia.org/"
    assert act.address == "Carrer de Mallorca 401"  # backfilled from the stored recommendation
    assert act.wikipedia_url and sagrada.about == EXTRACT
    assert cafe.about == "A cafe in Barcelona." and cafe.website == "https://cafe.example"
    assert dropped.about is None


def test_osm_address_drops_the_name_and_one_word_descriptions_are_ignored() -> None:
    from recommendation_system.places.parsing import description, street_address
    assert street_address("Els Quatre Gats, Carrer de Montsió, 3, Barcelona", "Els Quatre Gats") == \
        "Carrer de Montsió, 3, Barcelona"
    assert street_address("Carrer de Montsió, 3", "Els Quatre Gats") == "Carrer de Montsió, 3"
    assert description({"description": "restaurant"}) is None
    assert description({"description": "Modernist café where Picasso showed his work"}) is not None
