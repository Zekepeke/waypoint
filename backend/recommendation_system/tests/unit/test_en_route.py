import asyncio
from datetime import datetime, timezone

from recommendation_system import engine
from recommendation_system.domain import LatLng, Place, Route, RouteLeg
from recommendation_system.search.en_route import insert_in_order, pick_en_route_cities, spare_days
from recommendation_system.search.route_frame import RouteFrame
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import road_trip_request, stop, without_en_route

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


def straight(a: LatLng, b: LatLng, hours: float) -> Route:
    steps = 400
    line = [LatLng(a.lat + (b.lat - a.lat) * i / steps, a.lng + (b.lng - a.lng) * i / steps) for i in range(steps + 1)]
    from recommendation_system import geo
    return Route(polyline=line, legs=[RouteLeg(distance_km=geo.haversine_km(a, b), duration_min=hours * 60)])


def city(name, lat, lng, links=120, population=600_000):
    return Place(id=f"wd_{name}", name=name, location=LatLng(lat, lng), notability=links, primary_type="city",
                 types=("city",), population=population)


def test_spare_days_are_what_the_drive_and_the_travelers_stays_leave():
    route = straight(LatLng(32.78, -96.80), LatLng(34.05, -118.24), hours=20)
    assert spare_days(13, route, stays=1, max_drive_hours=6, min_days_per_stop=1) == 13 - 4 - 1


def test_cities_on_the_way_are_picked_near_the_road_and_away_from_the_stops(config):
    dallas, la = LatLng(32.78, -96.80), LatLng(34.05, -118.24)
    frame = RouteFrame.build(straight(dallas, la, hours=20), config.road_trip.route_resolution_km)
    mid = frame.line[len(frame.line) // 2]
    near_dallas = frame.line[10]  # under min_gap_from_stops_km from the start
    candidates = [
        city("On The Way", mid.lat, mid.lng),
        city("Far Off", mid.lat + 2.0, mid.lng),             # ~220 km off the road
        city("Suburb", near_dallas.lat, near_dallas.lng),
        city("Small", mid.lat, mid.lng + 0.5, links=5),       # not worth a trip of its own
        city("Too Close", mid.lat, mid.lng + 0.6),            # good, but under min_gap_km from the better one
    ]
    picked = pick_en_route_cities(candidates, frame, [dallas, la], 3, config)
    assert [p.name for _, p in picked] == ["On The Way"]


def test_added_cities_go_inside_the_leg_they_are_on():
    assert insert_in_order([0, 1, 2], [(0, 5), (0, 6), (1, 7)]) == [0, 5, 6, 1, 7, 2]
    assert insert_in_order([0, 1, 0], [(1, 4)]) == [0, 1, 4, 0]  # a round trip's way home


def test_a_long_drive_with_days_to_spare_stops_at_a_city_on_the_way(config):
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles")], endDate="2026-11-14")
    result = run(request, config)
    added = [s for s in result.stops if s.name not in ("Dallas", "Los Angeles")]
    assert added and all(s.days >= 1 for s in added)
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, added[0].index), (added[0].index, 1)]
    assert any("on the way" in w for w in result.warnings)
    la = next(s for s in result.stops if s.name == "Los Angeles")
    assert all(s.days <= la.days for s in added)  # the traveler's destination keeps the most days


def test_a_trip_without_days_to_spare_adds_nothing_and_the_travelers_stays_are_unchanged(config):
    request = road_trip_request()  # Dallas, the Grand Canyon, Yosemite in 10 days
    with_cities, without = run(request, config), run(request, without_en_route(config))
    assert [(s.name, s.days) for s in with_cities.stops] == [(s.name, s.days) for s in without.stops]
