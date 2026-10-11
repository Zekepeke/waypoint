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
from recommendation_system.places.wikimedia import classify
from recommendation_system.places.opening_hours import parse_opening_hours
from recommendation_system.places.parsing import parse_place

Handler = Callable[[httpx.Request], httpx.Response]


@pytest.fixture(autouse=True)
def _fresh_autocomplete_cache() -> None:
    opendata._autocomplete_cache.clear()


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
    assert (tapas.id, tapas.country_code, tapas.town) == ("osm_n42", "es", "Barcelona")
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
    # One request: fame comes from the landmark search, which shares the wd_ id, not a per-place lookup.
    assert len(seen) == 1 and client.request_count == 1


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
])
def test_wikipedia_descriptions_classify_places(config, description, expected):
    assert classify("Some title", description, config) == expected


def test_landmarks_are_classified_from_wikipedia_and_ranked_by_wikidata_fame(config):
    pages = [
        ("Sagrada Família", "Q48435", 82694, "Basilica under construction since 1882 in Barcelona, Spain", "Sagrada.jpg"),
        ("FC Barcelona", "Q7156", 238812, "Association football club in Spain", None),
        ("Casa Trinxet", "Q5049", 14000, "1904 building by Josep Puig i Cadafalch", None),
        ("La Boqueria", "Q1140716", 4000, "Public market in Barcelona, Spain", None),
        ("Some stub (Barcelona)", "Q999", 2100, "Church in Barcelona", None),
        ("Big Texan Steak Ranch", "Q7717822", 9800, "Restaurant in Texas, United States", None),
        ("List of tallest church buildings", "Q224969", 238717, "", None),
    ]
    sitelinks = {"Q48435": 109, "Q5049": 2, "Q1140716": 26, "Q999": 1, "Q7717822": 4}
    asked: list[str] = []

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
        assert "info" in params["prop"] and "description" in params["prop"]
        return httpx.Response(200, json={"query": {"pages": [
            {"title": t, "length": n, "description": d, "coordinates": [{"lat": 41.4, "lon": 2.17}],
             "pageprops": {"wikibase_item": q, **({"page_image_free": img} if img else {})}}
            for t, q, n, d, img in pages]}})

    client = _client(config, handler)
    places = asyncio.run(client.search_landmarks(LatLng(41.39, 2.17), 12))
    # Fame by Wikipedia editions, not article length: La Boqueria's short article still outranks a long one
    # about a demolished house, which (like the stub) isn't famous enough to keep.
    assert [p.name for p in places] == ["Sagrada Família", "La Boqueria", "Big Texan Steak Ranch"]
    sagrada, boqueria, texan = places
    assert (sagrada.id, sagrada.primary_type, sagrada.notability) == ("wd_Q48435", "church", 109)
    assert sagrada.types == ("church", "tourist_attraction")  # notable, so a sight whatever else it is
    assert sagrada.image_url and sagrada.image_url.endswith("Sagrada.jpg?width=800")
    assert boqueria.primary_type == "market"
    assert texan.types == ("restaurant",)  # famous restaurants stay meal spots
    assert "Q7156" not in asked  # classified away before the fame lookup
    assert client.request_count == 2  # one Wikipedia call, one Wikidata call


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
