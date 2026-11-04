"""How many requests a trip's searches cost: activities and meals share one request, scenic routing only samples the
roads it compares, and cities added on the way are searched lighter than the traveler's own stops."""
import asyncio

import httpx

from recommendation_system.domain import LatLng, Place
from recommendation_system.places import OpenDataPlacesClient
from recommendation_system.search.common import cover_stop
from recommendation_system.tests.fakes.places import FakePlacesClient, bowed_route, straight_line_route
from recommendation_system.tests.helpers import road_trip_request, stop


def _client(config, answer):
    client = OpenDataPlacesClient(geoapify_key="k", mapbox_token="", config=config,
                                  http=httpx.AsyncClient(), owns_http=False)
    asked: list[tuple[tuple[str, ...], int]] = []

    async def search(center, radius_km, categories, limit):
        asked.append((tuple(categories), limit))
        return answer(categories, limit)

    client.geoapify.search = search  # type: ignore[method-assign]
    return client, asked


def _places(kind: str, count: int, start: int = 0) -> list[Place]:
    return [Place(id=f"{kind}{i}", name=f"{kind} {i}", location=LatLng(41.38, 2.17), types=(kind,), primary_type=kind)
            for i in range(start, start + count)]


def test_things_to_do_and_places_to_eat_are_one_request_where_the_circle_isnt_full(config):
    client, asked = _client(config, lambda cats, limit: _places("museum", 20) + _places("restaurant", 15))
    found = asyncio.run(client.search_nearby(LatLng(41.38, 2.17), 1.234, ["museum", "restaurant"]))
    assert len(asked) == 1 and asked[0][1] == config.search.max_activity_results + config.search.max_meal_results
    assert len(found) == 35


def test_a_kind_crowded_out_of_a_full_circle_is_asked_for_again_on_its_own(config):
    full = config.search.max_activity_results + config.search.max_meal_results

    def answer(cats, limit):
        if limit == full:  # a dense city: the nearest are nearly all restaurants
            return _places("restaurant", full - 5) + _places("museum", 5)
        return _places("museum", limit, start=100)

    client, asked = _client(config, answer)
    found = asyncio.run(client.search_nearby(LatLng(41.39, 2.18), 2.345, ["museum", "restaurant"]))
    assert len(asked) == 2 and asked[1][1] == config.search.max_activity_results  # just the crowded-out kind
    assert sum(p.primary_type == "museum" for p in found) == 5 + config.search.max_activity_results


def test_a_bubble_is_one_search(config):
    from recommendation_system.domain import ResolvedStop
    barcelona = ResolvedStop(index=0, query="Barcelona", name="Barcelona", place_id="bcn",
                             location=LatLng(41.3874, 2.1686), radius_km=5)
    bubbles, areas = cover_stop(barcelona, 0, ["museums"], config)
    assert len(areas) == len(bubbles)
    assert set(config.meal_types()) <= set(areas[0].included_types)
    light, light_areas = cover_stop(barcelona, 0, ["museums"], config, max_bubbles=2)
    assert len(light) <= 2 and len(light_areas) == len(light)


def test_scenic_routing_samples_its_alternatives_within_one_budget_and_skips_a_leg_with_no_choice(config):
    from recommendation_system.search.road_trip import _scenic_leg

    a, b = LatLng(32.78, -96.80), LatLng(39.74, -104.99)  # about 1,100 km
    fast = straight_line_route([a, b], config)
    options = [fast, bowed_route(a, b, 40, 85, config), bowed_route(a, b, -40, 85, config)]

    class Client(FakePlacesClient):
        def __init__(self, cfg, routes):
            super().__init__(cfg)
            self.routes = routes

        async def compute_leg_routes(self, origin, destination, *, alternatives=False, avoid_highways=False):
            return [] if avoid_highways else self.routes

    many = Client(config, options)
    asyncio.run(_scenic_leg(many, a, b, 15, config))
    probes = sum(1 for kind, _ in many.calls if kind == "search_landmarks")
    assert 0 < probes <= config.road_trip.scenic_max_probes

    single = Client(config, [fast])
    route, sampled = asyncio.run(_scenic_leg(single, a, b, 15, config))
    assert route is fast and sampled == []
    assert not any(kind == "search_landmarks" for kind, _ in single.calls)


def test_a_city_added_on_the_way_is_searched_lighter_than_the_travelers_own_stops(config):
    from datetime import datetime, timezone

    from recommendation_system import engine

    client = FakePlacesClient(config)
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    result = asyncio.run(engine.generate(request, client, config, now=datetime(2026, 10, 1, tzinfo=timezone.utc)))
    added = [s for s in result.stops if s.name not in ("Dallas", "Los Angeles")]
    assert added and all(s.bubbles <= config.road_trip.en_route.max_bubbles for s in added)
