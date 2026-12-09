"""Open-data clients (Geoapify/OSM, Wikipedia, Mapbox) against httpx.MockTransport (no network),
and the OSM opening_hours parser."""

import asyncio
import time
from typing import Any, Callable

import httpx
import pytest

from app.errors import PlacesUnavailable, RouteNotDrivable
from recommendation_system import geo
from recommendation_system.domain import LatLng
from recommendation_system.places import OpenDataPlacesClient, opendata
from recommendation_system.domain import Place
from recommendation_system.places.wikimedia import classify, famous_only, fold_nearby
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.places.parsing import parse_place

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def _fresh_autocomplete_cache() -> None:
    opendata._autocomplete_cache.clear()
    opendata._search_cache.clear()
    opendata._fallback_search_cache.clear()
    opendata._area_cache.clear()


def _client(config, handler: Handler, geoapify: str = "geo-key", mapbox: str = "") -> OpenDataPlacesClient:
    return OpenDataPlacesClient(geoapify_key=geoapify, mapbox_token=mapbox, config=config,
                                http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))


def _feature(name: str, categories: list[str], **raw: Any) -> dict[str, Any]:
    return {"type": "Feature", "properties": {
        "name": name, "lat": 41.385, "lon": 2.181, "categories": categories, "country_code": "es",
        "city": "Barcelona", "formatted": f"{name}, Barcelona, Spain", "place_id": "51abc",
        "datasource": {"sourcename": "openstreetmap", "raw": {"osm_type": "n", "osm_id": 42, **raw}},
    }}


# --- opening_hours ---

@pytest.mark.parametrize("value, open_at, closed_at", [
    ("Mo-Su 09:00-20:00", [(1, 600)], [(1, 1230)]),
    ("Tu-Su 10:00-18:00", [(2, 700)], [(1, 700)]),  # closed Mondays
    ("Mo-Fr 10:00-14:00,16:00-20:00; Sa 10:00-14:00", [(3, 960), (6, 660)], [(3, 900), (6, 960), (0, 700)]),
    ("Mo-Su 18:00-02:00", [(5, 1380)], [(5, 600)]),  # past midnight
    ("Tu-Su 17:00-24:00+", [(2, 1320)], [(1, 1320)]),
    ("Mo-Su 09:00-20:00; Su off", [(6, 600)], [(0, 600)]),  # a later rule overrides
    ("Fr-Mo 10:00-16:00", [(0, 700), (1, 700), (5, 700)], [(3, 700)]),  # range wrapping the week
    ("Mo-Fr 08:00-18:00; PH off", [(1, 600)], [(0, 600)]),
])
def test_osm_opening_hours(value, open_at, closed_at):
    from recommendation_system.domain import Place
    place = Place(id="p", name="p", location=LatLng(0, 0), opening_periods=parse_opening_hours(value))
    assert place.opening_periods
    assert all(place.is_open_for(day, minute, minute + 30) for day, minute in open_at)
    assert not any(place.is_open_for(day, minute, minute + 30) for day, minute in closed_at)


def test_osm_opening_hours_unreadable_or_always():
    assert parse_opening_hours("24/7") == [{"open": {"day": 0, "hour": 0, "minute": 0}}]
    assert parse_opening_hours("by appointment") is None  # unknown: the scheduler treats it as open
    assert parse_opening_hours("Apr-Oct: Mo-Su 10:00-18:00") is None  # seasonal only
    assert parse_opening_hours(None) is None


# --- Geoapify parsing ---

def test_osm_place_maps_to_waypoint_types_and_cuisines(config):
    tapas = parse_place(_feature("Tosca del Carme", ["catering", "catering.restaurant", "catering.restaurant.tapas"],
                                 cuisine="tapas;spanish", opening_hours="Mo-Su 10:00-02:00", website="https://t.es"),
                        config)
    assert tapas is not None
    assert tapas.primary_type == "tapas_restaurant" and {"spanish_restaurant", "restaurant"} <= set(tapas.types)
    assert config.category_of(tapas.primary_type, tapas.types) == "restaurant"
    assert (tapas.id, tapas.country_code, tapas.town) == ("osm_N42", "es", "Barcelona")
    assert tapas.opening_periods and tapas.website == "https://t.es"

    church = parse_place(_feature("Basílica de la Sagrada Família",
                                  ["religion", "religion.place_of_worship.christianity", "tourism.attraction"],
                                  wikidata="Q48435"), config)
    assert church is not None and church.id == "wd_Q48435"  # merges with the Wikipedia sighting
    assert church.primary_type == "church" and "tourist_attraction" in church.types


def test_osm_minor_features_need_a_wikidata_link(config):
    plaque = _feature("Eugenio d'Ors", ["tourism", "tourism.sights", "tourism.sights.memorial"])
    assert parse_place(plaque, config) is None
    fountain = _feature("Font de Canaletes", ["tourism.attraction.fountain"], wikidata="Q1")
    assert parse_place(fountain, config) is not None
    water = _feature("01-067", ["amenity", "amenity.drinking_water"])
    assert parse_place(water, config) is None


def test_numeric_osm_names_are_text(config):
    place = parse_place(_feature(1881, ["catering.restaurant"], brand=365), config)  # type: ignore[arg-type]
    assert place is not None and (place.name, place.brand) == ("1881", "365")


def test_chain_branches_carry_their_brand(config):
    mcd = parse_place(_feature("McDonald's", ["catering.fast_food.burger"], brand="McDonald's"), config)
    assert mcd is not None and mcd.brand == "McDonald's" and mcd.primary_type == "fast_food_restaurant"


# --- Geoapify client ---

def test_nearby_search_asks_for_named_places_in_mapped_categories(config):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if request.url.host == "www.wikidata.org":
            return httpx.Response(200, json={"entities": {"Q1365036": {"sitelinks": {f"w{i}": {} for i in range(31)}}}})
        return httpx.Response(200, json={"features": [
            _feature("Museu Picasso", ["entertainment.museum"], wikidata="Q1365036", opening_hours="Tu-Su 10:00-19:00"),
            _feature("Some plaque", ["tourism.sights.memorial"]),
        ]})

    client = _client(config, handler)
    [place] = asyncio.run(client.search_nearby(LatLng(41.38, 2.17), 2.5, ["museum", "art_gallery"]))
    params = seen[0].url.params
    assert params["categories"] == "entertainment.museum,entertainment.culture.gallery"
    assert params["conditions"] == "named" and params["filter"] == "circle:2.17,41.38,2500"
    assert params["limit"] == str(config.search.max_activity_results)
    assert (place.id, place.name, place.wikidata) == ("wd_Q1365036", "Museu Picasso", "Q1365036")
    assert place.is_open_for(2, 11 * 60, 12 * 60) and not place.is_open_for(1, 11 * 60, 12 * 60)
    # Fame for places linked to Wikidata, in one batched lookup, so a sight no landmark search found still ranks.
    assert place.notability == 31
    assert [r.url.host for r in seen] == ["api.geoapify.com", "www.wikidata.org"] and client.request_count == 2


def test_osm_fame_lookups_can_be_switched_off(config):
    config = config.model_copy(deep=True)
    config.sources.osm_fame_lookups = False
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        return httpx.Response(200, json={"features": [_feature("Museu Picasso", ["entertainment.museum"], wikidata="Q1365036")]})

    [place] = asyncio.run(_client(config, handler).search_nearby(LatLng(41.38, 2.17), 2.5, ["museum"]))
    assert place.notability == 0 and hosts == ["api.geoapify.com"]


def _geoapify_option(place_id: str, name: str, result_type: str, category: str) -> dict[str, Any]:
    return {"properties": {"place_id": place_id, "name": name, "result_type": result_type, "category": category,
                           "formatted": f"{name}, California, United States"}}


def _photon_feature(osm: str, name: str, key: str, value: str, kind: str) -> dict[str, Any]:
    return {"properties": {"osm_type": osm[0], "osm_id": int(osm[1:]), "osm_key": key, "osm_value": value,
                           "type": kind, "name": name, "state": "California", "country": "United States"}}


PHOTON_YOSEMITE = {"features": [
    _photon_feature("N154359536", "Yosemite", "place", "hamlet", "district"),  # not an area we plan around
    _photon_feature("R1643367", "Yosemite National Park", "leisure", "nature_reserve", "other"),
    _photon_feature("R1643367", "Yosemite National Park", "boundary", "national_park", "other"),  # same element
    _photon_feature("W164026487", "Yosemite Conservation Heritage Center", "tourism", "museum", "house"),
]}


def test_autocomplete_uses_geoapify_ranking_plus_photons_parks(config):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            return httpx.Response(200, json=PHOTON_YOSEMITE)
        return httpx.Response(200, json={"features": [
            _geoapify_option("c1", "Yosemite Lakes", "city", "populated_place"),
            _geoapify_option("b1", "Yosemite Lodge", "amenity", "accommodation.hotel"),  # a business: dropped
        ]})

    client = _client(config, handler)
    options = asyncio.run(client.autocomplete("Yosemite"))
    # The park leads: it starts with what was typed and nothing is named exactly "Yosemite".
    assert [(o.name, o.place_id) for o in options] == [("Yosemite National Park", "osm_R1643367"),
                                                       ("Yosemite Lakes", "c1")]
    # Asked again, it's answered from the cache.
    count = client.request_count
    assert [o.name for o in asyncio.run(client.autocomplete("  yosemite "))] == [o.name for o in options]
    assert client.request_count == count


def test_autocomplete_answers_with_photon_when_geoapify_is_slow(config):
    fast = config.model_copy(deep=True)
    fast.search.geoapify_autocomplete_wait_s = 0.05

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            return httpx.Response(200, json=PHOTON_YOSEMITE)
        await asyncio.sleep(1)  # Geoapify on a bad day
        return httpx.Response(200, json={"features": []})

    client = OpenDataPlacesClient(geoapify_key="k", mapbox_token="", config=fast,
                                  http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    t0 = time.perf_counter()
    options = asyncio.run(client.autocomplete("Yosemite"))
    assert time.perf_counter() - t0 < 0.5  # didn't wait for Geoapify
    assert [o.name for o in options] == ["Yosemite National Park"]


def test_autocomplete_falls_back_to_geoapify_when_photon_fails(config):
    fast = config.model_copy(deep=True)
    fast.search.geoapify_autocomplete_wait_s = 0.05

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            raise httpx.ReadTimeout("timed out")
        await asyncio.sleep(0.1)  # Geoapify took longer than wait_s
        return httpx.Response(200, json={"features": [
            _geoapify_option("c1", "San Diego", "city", "populated_place"),
        ]})

    client = OpenDataPlacesClient(geoapify_key="k", mapbox_token="", config=fast,
                                  http=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    options = asyncio.run(client.autocomplete("San Diego"))
    assert [o.name for o in options] == ["San Diego"]


def test_place_area_loads_bounds_and_country(config):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params["id"] == "unknown":
            return httpx.Response(400, json={"error": "Bad Request"})
        return httpx.Response(200, json={"features": [{
            "bbox": [2.0525, 41.3170, 2.2284, 41.4679],
            "properties": {"name": "Barcelona", "lat": 41.3828, "lon": 2.1774, "country_code": "es",
                           "categories": ["administrative", "administrative.district_level"], "place_id": "51bcn"},
        }]})

    client = _client(config, handler)
    stop = asyncio.run(client.place_area("51bcn", 0, "Barcelona"))
    assert stop is not None and stop.place_id == "51bcn"
    assert stop is not None and "area" in stop.types and stop.country_code == "es"
    assert stop.viewport == (LatLng(41.3170, 2.0525), LatLng(41.4679, 2.2284))
    assert 11 < stop.radius_km < 11.3  # half the diagonal
    assert asyncio.run(client.place_area("unknown", 0, "x")) is None


def test_place_area_resolves_photon_osm_ids(config):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"features": [{
            "bbox": [2.0525, 41.3170, 2.2284, 41.4679],
            "properties": {"name": "Barcelona", "lat": 41.3828, "lon": 2.1774, "country_code": "es",
                           "categories": ["administrative"]},
        }]})

    stop = asyncio.run(_client(config, handler).place_area("osm_R347950", 0, "Barcelona"))
    assert seen[0].url.params["osm_id"] == "347950" and seen[0].url.params["osm_type"] == "r"
    assert stop is not None and stop.place_id == "osm_R347950" and "area" in stop.types


def test_missing_geoapify_key_is_places_unavailable(config):
    with pytest.raises(PlacesUnavailable):
        asyncio.run(_client(config, lambda r: httpx.Response(200, json={}), geoapify="").search_nearby(
            LatLng(41.39, 2.17), 2, ["museum"]))


def test_geoapify_errors_become_places_unavailable(config):
    client = _client(config, lambda request: httpx.Response(401, json={"message": "Invalid apiKey"}))
    with pytest.raises(PlacesUnavailable):
        asyncio.run(client.search_nearby(LatLng(0, 0), 5, ["museum"]))


# --- Wikipedia landmarks ---

@pytest.mark.parametrize("description, expected", [
    ("Basilica under construction since 1882 in Barcelona, Spain", "church"),
    ("Building in Barcelona, Spain", "tourist_attraction"),
    ("Art museum in Palau Nacional, Barcelona", "museum"),
    ("Public park system in Barcelona, Spain", "park"),
    ("Vertical rock formation in Yosemite National Park, California, US", "natural_feature"),
    ("Building in Wichita Falls, Texas, US", "tourist_attraction"),  # the place's name isn't what it is
    ("National park in California, United States", "national_park"),
    ("Granite dome in Yosemite", "natural_feature"),
    ("Arch in Barcelona, Spain by Josep Vilaseca i Casanovas", "historical_landmark"),
    ("Natural arch in Utah", "natural_feature"),
    ("Diplomatic mission of the Philippines in Barcelona, Spain", None),
    ("Restaurant in Texas, United States", "restaurant"),
    ("Association football club in Spain", None),
    ("Multi-sport event in Barcelona, Catalonia, Spain", None),
    ("Human settlement in Ciutat Vella, Barcelona", None),
    ("Public university in Barcelona, Catalonia, Spain", None),
    (None, None),
    # Real descriptions of headline sights an earlier rule set dropped.
    ("Ancient Roman amphitheater in Rome", "historical_landmark"),  # the Colosseum
    ("Ancient citadel above the city of Athens", "historical_landmark"),  # "city" is where, not what
    ("Sidewalk attraction in Los Angeles, California", "tourist_attraction"),
    # Kinds kept only when famous (see test_famous_only_kinds_need_more_fame) are typed as attractions.
    ("Office skyscraper in Manhattan, New York", "tourist_attraction"),
    ("Thoroughfare in Barcelona, Spain", "tourist_attraction"),
    ("Island in San Francisco Bay, California, US", "tourist_attraction"),
    ("Football stadium in Barcelona, Catalonia, Spain", None),  # too many stadiums are "famous"
    ("Railway terminal in Manhattan, New York", "tourist_attraction"),  # famous terminals stay (Grand Central)
    # Not places to visit.
    ("Ecclesiastical jurisdiction of the Catholic Church: Diocese of Rome", None),
    ("Diocese of the Catholic Church in Italy", None),
    ("Fresco by Michelangelo", None),
    ("Catholic religious order", None),
    ("Male religious congregation of the Catholic Church", None),  # the Jesuits
    ("Personal prelature of the Catholic Church", None),  # Opus Dei
    # Found by the itinerary review: districts, places that are gone, and other non-visits.
    ("District and municipality in Istanbul, Turkey", None),
    ("Business district in Île-de-France, France", None),
    ("Historic district in Paris, France", "tourist_attraction"),  # famous-only, like a neighborhood
    ("Royal and imperial palace in Paris (1564–1883)", None),
    ("Fortress in Paris (1370 – 1789/90)", None),
    ("Former train station in New York City", None),
    ("Defunct restaurant in New York City", None),
    ("Opera house in Chicago destroyed in 1871 great fire", None),
    ("Ruins of a Roman temple destroyed in 70 AD", "place_of_worship"),  # kept: the ruins are the sight
    ("Cathedral in Paris, France, built 1163–1345", "church"),  # a build date isn't a closing date
    ("Mosque and former church in Istanbul, Turkey", "mosque"),
    ("Railway station in Prague, Czech Republic", None),
    ("Mountain range of the Transverse Ranges in California, United States", None),
    ("Baseball park in Chicago, Illinois, U.S.", None),
])
def test_wikipedia_descriptions_classify_places(config, description, expected):
    assert classify("Some title", description, config) == expected


@pytest.mark.parametrize("description, expected", [
    ("Office skyscraper in Manhattan, New York", True),
    ("Historic street in the French Quarter of New Orleans", True),
    ("Basilica under construction since 1882 in Barcelona, Spain", False),
    ("Neighborhood park", True),
    (None, False),
])
def test_famous_only_kinds(config, description, expected):
    assert famous_only(description, config) is expected


def test_landmark_next_to_a_more_famous_one_is_folded_into_it():
    basilica = Place(id="wd_1", name="St. Peter's Basilica", location=LatLng(41.90220, 12.45390), notability=110)
    pieta = Place(id="wd_2", name="Pietà", location=LatLng(41.90230, 12.45395), notability=70)
    chapel = Place(id="wd_3", name="Sistine Chapel", location=LatLng(41.90290, 12.45450), notability=100)  # ~90 m
    kept = fold_nearby([pieta, chapel, basilica], within_m=60)
    assert [p.name for p in kept] == ["St. Peter's Basilica", "Sistine Chapel"]
    assert kept[0].includes == ("Pietà",)


def test_fame_lookup_failures_still_answer(config):
    """A malformed Wikidata reply must not leave searches waiting on their fame forever."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(200, content=b"<html>not json</html>")

    client = _client(config, handler)
    counts = asyncio.run(asyncio.wait_for(client.wikimedia.sitelink_counts(["Q1", "Q2"]), timeout=2))
    assert counts == {"Q1": 0, "Q2": 0}


def test_landmarks_are_classified_from_wikipedia_and_ranked_by_wikidata_fame(config):
    pages = [
        ("Sagrada Família", "Q48435", 82694, "Basilica under construction since 1882 in Barcelona, Spain", "Sagrada.jpg"),
        ("FC Barcelona", "Q7156", 238812, "Association football club in Spain", None),
        ("Casa Trinxet", "Q5049", 14000, "1904 building by Josep Puig i Cadafalch", None),
        ("Times Square", "Q11259", 90000, "Intersection and area in Manhattan, New York", None),
        ("Carrer de Petritxol", "Q2", 3000, "Street in Barcelona, Spain", None),
        ("La Boqueria", "Q1140716", 4000, "Public market in Barcelona, Spain", None),
        ("Some stub (Barcelona)", "Q999", 2100, "Church in Barcelona", None),
        ("Big Texan Steak Ranch", "Q7717822", 9800, "Restaurant in Texas, United States", None),
        ("List of tallest church buildings", "Q224969", 238717, "", None),
    ]
    sitelinks = {"Q48435": 109, "Q5049": 2, "Q1140716": 26, "Q999": 1, "Q7717822": 4, "Q11259": 60, "Q2": 6}
    asked: list[str] = []
    sorts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.host == "www.wikidata.org":
            assert params["props"] == "sitelinks"
            ids = params["ids"].split("|")
            asked.extend(ids)
            return httpx.Response(200, json={"entities": {
                q: {"sitelinks": {f"w{i}": {} for i in range(sitelinks[q])}} for q in ids}})
        assert request.url.host == "en.wikipedia.org"
        assert params["generator"] == "geosearch" and params["ggsradius"] == "10000"
        sorts.append(params["ggssort"])
        assert "info" in params["prop"] and "description" in params["prop"]
        return httpx.Response(200, json={"query": {"pages": [
            {"pageid": i, "title": t, "length": n, "description": d, "coordinates": [{"lat": 41.4 + i / 100, "lon": 2.17}],
             "pageprops": {"wikibase_item": q, **({"page_image_free": img} if img else {})}}
            for i, (t, q, n, d, img) in enumerate(pages)]}})

    client = _client(config, handler)
    places = asyncio.run(client.search_landmarks(LatLng(41.39, 2.17), 12))
    # Fame by Wikipedia editions, not article length: La Boqueria's short article still outranks a long one
    # about a demolished house, which (like the stub) isn't famous enough to keep.
    # A famous intersection is a sight; an ordinary street isn't.
    assert [p.name for p in places] == ["Sagrada Família", "Times Square", "La Boqueria", "Big Texan Steak Ranch"]
    sagrada, _, boqueria, texan = places
    assert (sagrada.id, sagrada.primary_type, sagrada.notability) == ("wd_Q48435", "church", 109)
    assert sagrada.types == ("church", "tourist_attraction")  # notable, so a sight whatever else it is
    assert sagrada.image_url and sagrada.image_url.endswith("Sagrada.jpg?width=800")
    assert boqueria.primary_type == "market"
    assert texan.types == ("restaurant",)  # famous restaurants stay meal spots
    assert "Q7156" not in asked  # classified away before the fame lookup
    # Wikipedia asked once per sort (both answers merged, no duplicates), then one Wikidata call.
    assert sorted(sorts) == ["distance", "relevance"] and client.request_count == 3 and len(asked) == len(set(asked))


# --- Routing ---

def test_mapbox_routes_with_alternatives_and_avoiding_motorways(config):
    line = [LatLng(41.3851, 2.1734), LatLng(41.0, 1.0), LatLng(40.4168, -3.7038)]

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.mapbox.com"
        params = request.url.params
        assert params["geometries"] == "polyline6" and params["access_token"] == "mb"
        routes = [{"geometry": geo.encode_polyline(line, 6), "legs": [{"distance": 622000, "duration": 20880}]}]
        if params["alternatives"] == "true":
            routes.append({"geometry": geo.encode_polyline(line[::2], 6), "legs": [{"distance": 699000, "duration": 23520}]})
        if params.get("exclude") == "motorway":
            routes = [{"geometry": geo.encode_polyline(line, 6), "legs": [{"distance": 643000, "duration": 36720}]}]
        return httpx.Response(200, json={"code": "Ok", "routes": routes})

    client = _client(config, handler, mapbox="mb")
    both = asyncio.run(client.compute_leg_routes(line[0], line[-1], alternatives=True))
    assert [(round(r.legs[0].distance_km), round(r.legs[0].duration_min)) for r in both] == [(622, 348), (699, 392)]
    assert both[0].polyline == line
    [slow] = asyncio.run(client.compute_leg_routes(line[0], line[-1], avoid_highways=True))
    assert round(slow.legs[0].duration_min) == 612


def test_routing_falls_back_to_geoapify_without_mapbox(config):
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.geoapify.com" and request.url.path == "/v1/routing"
        return httpx.Response(200, json={"results": [{
            "legs": [{"distance": 315000, "time": 10200}, {"distance": 322000, "time": 10740}],
            "geometry": [[{"lat": 41.38, "lon": 2.17}, {"lat": 41.64, "lon": -0.88}],
                         [{"lat": 41.64, "lon": -0.88}, {"lat": 40.41, "lon": -3.70}]],
        }]})

    route = asyncio.run(_client(config, handler).compute_route(
        [LatLng(41.38, 2.17), LatLng(41.64, -0.88), LatLng(40.41, -3.70)]))
    assert [(l.distance_km, l.duration_min) for l in route.legs] == [(315, 170), (322, 179)]
    assert len(route.polyline) == 3  # the shared point between legs isn't repeated


def test_no_road_is_route_not_drivable(config):
    client = _client(config, lambda r: httpx.Response(200, json={"code": "NoRoute", "routes": []}), mapbox="mb")
    with pytest.raises(RouteNotDrivable):
        asyncio.run(client.compute_route([LatLng(21.3, -157.8), LatLng(34.0, -118.2)]))


def test_each_sort_gets_its_own_fame_lookups_and_relevance_keeps_wikipedias_ranking(config):
    """By relevance, Wikipedia's own ranking decides what gets a fame lookup (the Statue of Liberty ranks 5th
    from lower Manhattan but 128th by article length); by distance, the longest articles do."""
    config = config.model_copy(deep=True)
    config.sources.landmark_fame_lookups = 1
    asked: list[str] = []

    def page(i: int, title: str, qid: str, length: int, index: int) -> dict[str, Any]:
        return {"pageid": i, "title": title, "length": length, "index": index, "description": "Museum in New York",
                "coordinates": [{"lat": 40.7 + i / 100, "lon": -74.0}], "pageprops": {"wikibase_item": qid}}

    def handler(request: httpx.Request) -> httpx.Response:
        params = request.url.params
        if request.url.host == "www.wikidata.org":
            ids = params["ids"].split("|")
            asked.extend(ids)
            return httpx.Response(200, json={"entities": {q: {"sitelinks": {f"w{i}": {} for i in range(40)}} for q in ids}})
        if params["ggssort"] == "relevance":
            pages = [page(1, "Long but obscure", "Q1", 300_000, 2), page(2, "Famous", "Q2", 50_000, 1)]
        else:
            pages = [page(3, "Short nearby", "Q3", 2_000, 1), page(4, "Long nearby", "Q4", 90_000, 2)]
        return httpx.Response(200, json={"query": {"pages": pages}})

    places = asyncio.run(_client(config, handler).search_landmarks(LatLng(40.71, -74.0), 10))
    assert sorted(asked) == ["Q2", "Q4"]
    assert sorted(p.name for p in places) == ["Famous", "Long nearby"]


def test_repeated_searches_are_served_from_the_cache_as_fresh_copies(config):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.host)
        if request.url.host == "www.wikidata.org":
            return httpx.Response(200, json={"entities": {}})
        return httpx.Response(200, json={"features": [_feature("Museu Picasso", ["entertainment.museum"], wikidata="Q1")]})

    first = asyncio.run(_client(config, handler).search_nearby(LatLng(41.38, 2.17), 2.5, ["museum"]))
    second = asyncio.run(_client(config, handler).search_nearby(LatLng(41.38, 2.17), 2.5, ["museum"]))
    assert calls == ["api.geoapify.com", "www.wikidata.org"]  # the second trip spent nothing
    assert [p.name for p in second] == ["Museu Picasso"] and second[0] is not first[0]
    second[0].notability = 99  # a trip filling in fields doesn't change what the next one gets
    third = asyncio.run(_client(config, handler).search_nearby(LatLng(41.38, 2.17), 2.5, ["museum"]))
    assert third[0].notability == 0


def test_art_museums_are_art_galleries_too(config):
    from recommendation_system.places.wikimedia import extra_types
    assert extra_types("Art museum in Illinois, United States", config) == ["art_gallery"]
    assert extra_types("Natural history museum in London", config) == []


def test_osm_places_closed_every_day_are_never_candidates(config):
    pompidou = parse_place(_feature("Centre Pompidou", ["entertainment.museum"], opening_hours="off"), config)
    assert pompidou is not None and pompidou.opening_periods == [] and pompidou.business_status == "CLOSED"


def test_an_unsupported_geoapify_category_is_dropped_not_fatal(config):
    asked: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "www.wikidata.org":
            return httpx.Response(200, json={"entities": {}})
        categories = request.url.params["categories"]
        asked.append(categories)
        if "ski" in categories.split(","):
            return httpx.Response(400, json={"statusCode": 400, "error": "Bad Request",
                                             "message": 'Invalid parameters. Category "ski" is not supported.'})
        return httpx.Response(200, json={"features": [_feature("Museu Picasso", ["entertainment.museum"])]})

    places = asyncio.run(_client(config, handler).search_nearby(LatLng(41.38, 2.17), 2.5, ["museum", "ski_resort"]))
    assert [p.name for p in places] == ["Museu Picasso"]
    assert asked == ["entertainment.museum,ski", "entertainment.museum"]


# --- must-visit lookups: Photon search in a box, Geoapify details by OSM id ---

def _photon_poi(osm: str, name: str, key: str, value: str, lon: float, lat: float) -> dict[str, Any]:
    return {"geometry": {"type": "Point", "coordinates": [lon, lat]},
            "properties": {"osm_type": osm[0], "osm_id": int(osm[1:]), "osm_key": key, "osm_value": value,
                           "name": name, "street": "Carrer de Mallorca", "housenumber": "401", "city": "Barcelona",
                           "country": "Spain", "countrycode": "ES"}}


def test_must_visit_search_asks_photon_inside_the_trip_box(config):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json={"features": [
            _photon_poi("W23762981", "Sagrada Família", "tourism", "attraction", 2.1744, 41.4036),
            _photon_poi("W23762981", "Sagrada Família", "building", "church", 2.1744, 41.4036),  # same element
            _photon_poi("R347950", "Barcelona", "place", "city", 2.1774, 41.3828),
            _photon_poi("N3397396652", "Sagrada Família", "railway", "station", 2.1752, 41.4035),  # not a visit
            _photon_poi("W1", "Sagrada Família Apartments", "building", "apartments", 2.17, 41.40),  # nor this
        ]})

    client = _client(config, handler)
    box = (LatLng(41.31, 2.05), LatLng(41.47, 2.23))
    places = asyncio.run(client.search_places("sagrada", box))
    assert seen[0].url.host == "photon.komoot.io" and seen[0].url.params["bbox"] == "2.05,41.31,2.23,41.47"
    assert [(p.id, p.area) for p in places] == [("osm_W23762981", False), ("osm_R347950", True)]
    sagrada = places[0]
    assert sagrada.location == LatLng(41.4036, 2.1744) and sagrada.primary_type == "attraction"
    assert sagrada.address == "401 Carrer de Mallorca, Barcelona, Spain"
    assert client.geoapify.request_count == 0  # free: no Geoapify credit spent

    # Without a box, the search is ranked toward the trip instead.
    asyncio.run(client.search_places("eiffel", None, near=LatLng(41.38, 2.17)))
    assert "bbox" not in seen[-1].url.params and seen[-1].url.params["lat"] == "41.38"


def test_must_visit_search_falls_back_to_geoapify_geocoding(config):
    paths: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            return httpx.Response(503)
        paths.append(request.url.path)
        assert request.url.params["filter"] == "rect:2.05,41.31,2.23,41.47"
        return httpx.Response(200, json={"features": [
            {"properties": {"name": "Sagrada Família", "lat": 41.4036, "lon": 2.1744, "result_type": "amenity",
                            "category": "tourism.sights.place_of_worship", "formatted": "Sagrada Família, Barcelona",
                            "place_id": "51sag", "datasource": {"raw": {"osm_type": "w", "osm_id": 23762981}}}},
            {"properties": {"name": "Barcelona", "lat": 41.38, "lon": 2.17, "result_type": "city", "place_id": "51bcn"}},
        ]})

    places = asyncio.run(_client(config, handler).search_places("sagrada", (LatLng(41.31, 2.05), LatLng(41.47, 2.23))))
    assert [(p.id, p.area) for p in places] == [("osm_W23762981", False), ("51bcn", True)]
    # Sights by plain search, and the rest by autocomplete, which finishes a half-typed last word.
    assert sorted(paths) == ["/v1/geocode/autocomplete", "/v1/geocode/search"]


def test_a_must_visit_search_geoapify_answered_for_photon_is_kept_briefly_and_not_stored(config, monkeypatch):
    from recommendation_system.places import photon as photon_module

    photon_up = False

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            if not photon_up:
                return httpx.Response(503)
            return httpx.Response(200, json={"features": [{
                "geometry": {"coordinates": [2.1744, 41.4036]},
                "properties": {"osm_type": "W", "osm_id": 23762981, "name": "Sagrada Família",
                               "osm_key": "amenity", "osm_value": "place_of_worship"}}]})
        return httpx.Response(200, json={"features": [
            {"properties": {"name": "Sagrada Família School", "lat": 41.40, "lon": 2.17, "result_type": "amenity",
                            "place_id": "51school"}}]})

    client = _client(config, handler)
    kept: list[object] = []
    monkeypatch.setattr(client, "_keep", lambda *args, **kwargs: kept.append(args))
    box = (LatLng(41.31, 2.05), LatLng(41.47, 2.23))
    first = asyncio.run(client.search_places("sagrada", box))
    assert [p.name for p in first] == ["Sagrada Família School"]
    assert kept == []  # the stand-in isn't stored for the week
    # Within the next few minutes it's answered from memory; after them, Photon's answer is asked for again.
    assert [p.name for p in asyncio.run(client.search_places("sagrada", box))] == ["Sagrada Família School"]
    opendata._fallback_search_cache.clear()
    photon_up = True
    photon_module.reset_availability()  # its outage is over
    assert "Sagrada Família" in [p.name for p in asyncio.run(client.search_places("sagrada", box))]
    assert len(kept) == 1
    photon_module.reset_availability()


def test_must_visit_details_load_any_named_place_by_its_osm_id(config):
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        params = request.url.params
        if params.get("osm_id") == "1":  # gone from OSM
            return httpx.Response(404)
        if params.get("osm_id") == "347950":
            return httpx.Response(200, json={"features": [{"properties": {
                "name": "Barcelona", "lat": 41.38, "lon": 2.17, "categories": ["administrative", "populated_place"]}}]})
        # A bookshop: OSM categories Waypoint plans nothing for, but the traveler asked for it.
        return httpx.Response(200, json={"features": [_feature("Llibreria Petita", ["commercial.hobby.model"],
                                                              opening_hours="Mo-Sa 10:00-14:00")]})

    client = _client(config, handler)
    shop = asyncio.run(client.place_details("osm_N42"))
    assert seen[0].url.path == "/v2/place-details" and seen[0].url.params["osm_type"] == "n"
    assert shop is not None and shop.id == "osm_N42" and shop.name == "Llibreria Petita" and not shop.area
    assert shop.opening_periods  # OSM hours, for scheduling it while it's open
    assert asyncio.run(client.place_details("osm_N42")) is not None and len(seen) == 1  # cached
    city = asyncio.run(client.place_details("osm_R347950"))
    assert city is not None and city.area  # a town: a stop, not a must-visit
    assert asyncio.run(client.place_details("osm_N1")) is None


def test_routes_are_remembered_across_requests(config):
    line = [LatLng(41.3851, 2.1734), LatLng(40.4168, -3.7038)]
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"code": "Ok", "routes": [
            {"geometry": geo.encode_polyline(line, 6), "legs": [{"distance": 622000, "duration": 20880}]}]})

    first = asyncio.run(_client(config, handler, mapbox="mb").compute_route(line))
    again = asyncio.run(_client(config, handler, mapbox="mb").compute_route(line))  # another request's client
    assert len(calls) == 1
    assert again.polyline == first.polyline and again is not first  # a copy: callers may change theirs


def test_no_route_is_remembered_too(config):
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.path)
        return httpx.Response(200, json={"code": "NoRoute", "routes": []})

    for _ in range(2):
        with pytest.raises(RouteNotDrivable):
            asyncio.run(_client(config, handler, mapbox="mb").compute_route([LatLng(21.3, -157.8), LatLng(34.0, -118.2)]))
    assert len(calls) == 1


def test_wikipedia_image_links_resolve_to_the_same_file_on_the_cdn():
    from recommendation_system.places.wikimedia import commons_file_name, commons_url, direct_commons_urls

    guell, lower = commons_url("Park Güell 02.jpg"), commons_url("plaça reial.jpg")
    assert commons_file_name(guell) == "Park Güell 02.jpg"
    assert commons_file_name("https://example.org/x.jpg") is None

    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "commons.wikimedia.org" and request.url.params["iiurlwidth"] == "800"
        return httpx.Response(200, json={"query": {
            "normalized": [{"from": "File:plaça reial.jpg", "to": "File:Plaça reial.jpg"}],
            "pages": [
                {"title": "File:Park Güell 02.jpg", "imageinfo": [{"thumburl":
                    "https://thumb.wikimedia.org/wikipedia/commons/thumb/c/cb/Park_G%C3%BCell_02.jpg/960px-x.jpg"
                    "?utm_source=commons.wikimedia.org&utm_campaign=imageinfo"}]},
                {"title": "File:Plaça reial.jpg", "imageinfo": [{"thumburl": "https://upload.wikimedia.org/p.jpg"}]},
                {"title": "File:Gone.jpg", "missing": True},
            ]}})

    http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    gone = commons_url("Gone.jpg")
    direct = asyncio.run(direct_commons_urls(http, "test", [guell, lower, guell, gone, "https://example.org/x.jpg"]))
    assert direct == {
        guell: "https://thumb.wikimedia.org/wikipedia/commons/thumb/c/cb/Park_G%C3%BCell_02.jpg/960px-x.jpg",
        lower: "https://upload.wikimedia.org/p.jpg",
        gone: None,  # deleted from Commons: its link would only 404
    }


def test_wikipedia_image_links_that_cant_be_resolved_are_left_as_they_are():
    from recommendation_system.places.wikimedia import commons_url, direct_commons_urls

    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda request: httpx.Response(503)))
    assert asyncio.run(direct_commons_urls(http, "test", [commons_url("A.jpg")])) == {}


# --- Instant suggestions (Mapbox) and must-visit search speed ---

MAPBOX_DALLAS = {"features": [{"properties": {
    "name": "Dallas", "full_address": "Dallas, Texas, United States", "feature_type": "place",
    "coordinates": {"latitude": 32.7763, "longitude": -96.7969},
    "context": {"country": {"country_code": "US"}},
}}]}


def _slow_geoapify_handler(geoapify_delay_s: float):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.mapbox.com":
            return httpx.Response(200, json=MAPBOX_DALLAS)
        if request.url.host == "photon.komoot.io":
            raise httpx.ReadTimeout("down")
        if request.url.path == "/v1/geocode/reverse":
            assert request.url.params["type"] == "city"
            return httpx.Response(200, json={"features": [
                _geoapify_option("geo-dallas", "Dallas", "city", "populated_place")]})
        await asyncio.sleep(geoapify_delay_s)
        return httpx.Response(200, json={"features": [
            _geoapify_option("geo-dallas", "Dallas", "city", "populated_place")]})
    return handler


def test_instant_suggestions_come_from_mapbox_while_geoapify_is_slow(config):
    client = _client(config, _slow_geoapify_handler(1.0), mapbox="mb")

    async def run():
        t0 = time.perf_counter()
        quick, complete = await client.autocomplete_fast("Dallas")
        took = time.perf_counter() - t0
        full = await client.autocomplete("Dallas")  # the same search, already running: not asked again
        picked = await client.resolve_option(quick[0].place_id)
        return quick, complete, took, full, picked

    quick, complete, took, full, picked = asyncio.run(run())
    assert took < 0.5 and not complete
    assert [(o.name, o.description) for o in quick] == [("Dallas", "Dallas, Texas, United States")]
    assert quick[0].place_id.startswith(opendata.SUGGESTION_PREFIX)
    assert [o.place_id for o in full] == ["geo-dallas"]
    assert picked is not None and picked.place_id == "geo-dallas"  # what the trip stores: never Mapbox's


def test_instant_suggestions_are_the_full_list_when_it_answers_in_time(config):
    client = _client(config, _slow_geoapify_handler(0.0), mapbox="mb")
    options, complete = asyncio.run(client.autocomplete_fast("Dallas"))
    assert complete and [o.place_id for o in options] == ["geo-dallas"]


def test_an_unknown_or_expired_suggestion_does_not_resolve(config):
    client = _client(config, _slow_geoapify_handler(0.0), mapbox="mb")
    assert asyncio.run(client.resolve_option(opendata.SUGGESTION_PREFIX + "gone")) is None
    assert asyncio.run(client.resolve_option("geo-dallas")) is None  # not a suggestion


def test_must_visit_search_skips_photon_for_a_while_after_it_fails(config):
    hosts: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        hosts.append(request.url.host)
        if request.url.host == "photon.komoot.io":
            raise httpx.ReadTimeout("down")
        return httpx.Response(200, json={"features": []})

    client = _client(config, handler)
    asyncio.run(client.search_places("Reunion Tower", None))
    asyncio.run(client.search_places("Pecan Lodge", None))
    assert hosts.count("photon.komoot.io") == 1  # the second search went straight to Geoapify
    assert hosts.count("api.geoapify.com") == 4  # sights and anything, for each search


def test_must_visit_search_asks_geoapify_too_when_photon_is_slow(config):
    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            await asyncio.sleep(3)
            return httpx.Response(200, json={"features": []})
        return httpx.Response(200, json={"features": []})

    client = _client(config, handler)
    t0 = time.perf_counter()
    asyncio.run(client.search_places("Reunion Tower", None))
    assert time.perf_counter() - t0 < 1.5  # Geoapify answered; Photon wasn't waited for


def test_geoapify_must_visit_search_finds_the_sight_not_the_neighborhood_named_after_it(config):
    def feature(name: str, category: str, lat: float, importance: float, result_type: str = "amenity"):
        return {"properties": {"name": name, "lat": lat, "lon": 2.17, "category": category,
                               "result_type": result_type, "place_id": f"p-{name}-{lat}", "formatted": name,
                               "rank": {"importance": importance}}}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.params.get("type") == "amenity":
            return httpx.Response(200, json={"features": [
                feature("CASA", "commercial.furniture_and_interior", 41.38, 0.0001),
                feature("Batlló House", "tourism.attraction", 41.39, 0.49),
            ]})
        # Geoapify's plain search prefers areas: a neighborhood of the same name elsewhere.
        return httpx.Response(200, json={"features": [
            feature("Batlló", "populated_place", 41.72, 0.1, result_type="suburb"),
        ]})

    places = asyncio.run(_client(config, handler).geoapify.search_places("Casa Batllo", None))
    assert [p.name for p in places] == ["Batlló House", "CASA", "Batlló"]
    assert places[-1].area  # the neighborhood is still offered, as a town or region, last



def test_after_a_failure_photon_is_tried_again_without_being_waited_for(config, monkeypatch):
    from recommendation_system.places import photon as photon_module

    async def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "photon.komoot.io":
            await asyncio.sleep(3)  # back from its outage, but slow
            return httpx.Response(200, json={"features": []})
        return httpx.Response(200, json={"features": []})

    photon_module._mark_down()
    monkeypatch.setattr(photon_module, "_down_until", 0.0)  # its minute off is over: it's tried again
    t0 = time.perf_counter()
    asyncio.run(_client(config, handler).search_places("Reunion Tower", None))
    assert time.perf_counter() - t0 < 0.5  # Geoapify was asked at once, not after PHOTON_HEDGE_S
