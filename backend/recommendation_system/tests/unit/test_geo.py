import pytest

from recommendation_system import geo
from recommendation_system.domain import LatLng


def test_decode_polyline_matches_googles_documented_example():
    points = geo.decode_polyline("_p~iF~ps|U_ulLnnqC_mqNvxq`@")
    assert [(round(p.lat, 3), round(p.lng, 3)) for p in points] == [
        (38.5, -120.2),
        (40.7, -120.95),
        (43.252, -126.453),
    ]


def test_haversine_dallas_to_houston_is_about_362_km():
    assert geo.haversine_km(LatLng(32.7767, -96.7970), LatLng(29.7604, -95.3698)) == pytest.approx(362, abs=5)


def test_sample_along_spaces_points_evenly():
    line = [LatLng(0, 0), LatLng(0, 1)]  # ~111 km along the equator
    samples = geo.sample_along(line, 25)
    assert [round(km) for _, km in samples] == [25, 50, 75, 100]


def test_project_onto_route_gives_detour_and_along_distance():
    line = [LatLng(0, 0), LatLng(0, 1)]
    detour, along = geo.project_onto_route(LatLng(0.05, 0.5), line, geo.cumulative_km(line))
    assert detour == pytest.approx(5.56, abs=0.05)
    assert along == pytest.approx(55.6, abs=0.2)


def test_balanced_clusters_is_deterministic_and_respects_capacity():
    west = [LatLng(41.38, 2.10 + i * 0.001) for i in range(4)]
    east = [LatLng(41.38, 2.25 + i * 0.001) for i in range(4)]
    points = [p for pair in zip(west, east) for p in pair]
    first = geo.balanced_clusters(points, k=2, capacity=4)
    assert first == geo.balanced_clusters(points, k=2, capacity=4)
    assert sorted(first.count(c) for c in set(first)) == [4, 4]
    # West and east points never share a cluster.
    assert len({first[i] for i in range(0, 8, 2)}) == 1
    assert len({first[i] for i in range(1, 8, 2)}) == 1


BARCELONA_VIEWPORT = (LatLng(41.3200, 2.0524), LatLng(41.4695, 2.2280))


def test_bubbles_cover_every_point_of_the_city():
    center, ns, ew = geo.area_extent(LatLng(41.3874, 2.1686), BARCELONA_VIEWPORT, 4, 20)
    radius = geo.bubble_radius(ns, ew, 15, 2.5, 0.5, 1.0, 50)
    centers = geo.hex_bubbles(center, ns, ew, radius)
    assert 15 <= len(centers) <= 35
    # A 1 km grid over the whole viewport, corners included: every point is inside some bubble.
    steps_ns, steps_ew = int(ns), int(ew)
    for i in range(steps_ns + 1):
        for j in range(steps_ew + 1):
            point = geo.offset_km(center, -ns / 2 + ns * i / steps_ns, -ew / 2 + ew * j / steps_ew)
            assert min(geo.haversine_km(point, c) for c in centers) <= radius + 0.01


def test_bigger_places_get_both_bigger_bubbles_and_more_of_them():
    sizes = [(span, geo.bubble_radius(span, span, 15, 2.5, 0.5, 1.0, 50)) for span in (10, 20, 60, 200)]
    counts = [len(geo.hex_bubbles(LatLng(0, 0), span, span, radius)) for span, radius in sizes]
    radii = [radius for _, radius in sizes]
    assert radii == sorted(radii) and len(set(radii)) == len(radii)
    assert counts == sorted(counts) and len(set(counts)) == len(counts)
    # A 200 km area doesn't get 20 km-area bubbles, and doesn't just get the same count either.
    assert radii[3] > 3 * radii[1]
    assert counts[3] > 5 * counts[1]


@pytest.mark.parametrize("exponent, same", [(0.0, "radius"), (1.0, "count")])
def test_the_exponent_moves_growth_between_size_and_count(exponent, same):
    small = geo.bubble_radius(20, 20, 15, 2.5, exponent, 0.1, 50)
    large = geo.bubble_radius(200, 200, 15, 2.5, exponent, 0.1, 50)
    if same == "radius":
        assert small == large
    else:
        assert len(geo.hex_bubbles(LatLng(0, 0), 20, 20, small)) == len(geo.hex_bubbles(LatLng(0, 0), 200, 200, large))


def test_a_bigger_area_gets_more_bubbles_of_the_same_size_with_no_cap():
    radius = 2.0
    city = geo.hex_bubbles(LatLng(41.39, 2.17), 16, 16, radius)
    with_surroundings = geo.hex_bubbles(LatLng(41.39, 2.17), 16 + 2 * 30, 16 + 2 * 30, radius)
    assert len(with_surroundings) > 10 * len(city)


def test_bubble_radius_stays_within_its_bounds():
    assert geo.bubble_radius(1, 1, 15, 2.5, 0.5, 1.0, 50) == 1.0  # a tiny town
    assert geo.bubble_radius(10000, 10000, 15, 2.5, 1.0, 1.0, 50) == 50  # search.max_radius_km


def test_small_viewports_get_the_minimum_span_and_missing_ones_use_the_default():
    tiny = (LatLng(35, -110), LatLng(35.001, -109.999))
    _, ns, ew = geo.area_extent(LatLng(35, -110), tiny, 4, 20)
    assert (ns, ew) == (4, 4)
    _, ns, ew = geo.area_extent(LatLng(35, -110), None, 4, 20)
    assert (ns, ew) == (20, 20)


def test_a_buffer_around_the_stop_adds_bubbles_without_resizing_them(config):
    from recommendation_system.domain import ResolvedStop
    from recommendation_system.search.common import cover_stop

    def stop() -> ResolvedStop:
        return ResolvedStop(0, "Barcelona", "Barcelona", "id", LatLng(41.3874, 2.1686), 0, BARCELONA_VIEWPORT)

    unbudgeted = config.model_copy(deep=True)
    unbudgeted.search.max_bubbles_per_stop = 1000
    city, _ = cover_stop(stop(), 0, ["museums"], unbudgeted)
    wider, _ = cover_stop(stop(), 0, ["museums"], unbudgeted, buffer_km=32)  # ~20 miles of surroundings
    assert {b.radius_km for b in wider} == {city[0].radius_km}
    assert len(wider) > 5 * len(city)


def test_the_bubble_budget_grows_bubbles_instead_of_adding_more(config):
    """Each bubble is two searches, so the 5 s budget caps them per stop; past it they only get bigger."""
    from recommendation_system.domain import ResolvedStop
    from recommendation_system.search.common import cover_stop

    stop = ResolvedStop(0, "Barcelona", "Barcelona", "id", LatLng(41.3874, 2.1686), 0, BARCELONA_VIEWPORT)
    bubbles, areas = cover_stop(stop, 0, ["museums"], config)  # 23 bubbles without the budget
    assert len(bubbles) <= config.search.max_bubbles_per_stop
    assert len(areas) == len(bubbles)  # one search per bubble, for things to do and places to eat
    assert bubbles[0].radius_km > config.search.bubble_reference_radius_km


def test_the_first_landmark_search_is_at_the_place_itself_not_the_middle_of_its_bounds(config):
    """Rome's bounds reach the coast and New York's middle is in the harbor: the sights cluster around the
    place's own point, so that is where the first landmark search goes, whatever the grid does."""
    from recommendation_system.domain import ResolvedStop
    from recommendation_system.search.common import landmark_areas, mark_area

    rome = LatLng(41.8933, 12.4829)
    lopsided = (LatLng(41.65, 12.23), LatLng(42.05, 12.86))  # roughly Rome's bounds, coast included
    stop = ResolvedStop(0, "Rome", "Roma", "osm_R41485", rome, 0, lopsided)
    mark_area(stop, config)
    areas = landmark_areas(stop, config)
    assert areas[0].center == rome and all(a.landmarks for a in areas)
    assert len(areas) <= config.search.max_landmark_searches_per_stop
    assert all(geo.haversine_km(a.center, rome) > config.search.landmark_radius_km / 2 for a in areas[1:])


def test_a_huge_area_is_cut_around_the_place_and_never_exceeds_the_bubble_budget(config):
    """Tokyo Metropolis runs 1,000 km south to the Ogasawara Islands: plan around Tokyo itself."""
    from recommendation_system.domain import ResolvedStop
    from recommendation_system.search.common import cover_stop

    tokyo = LatLng(35.6812, 139.7671)
    with_islands = (LatLng(24.2, 136.0), LatLng(35.9, 142.3))
    center, ns, ew = geo.area_extent(tokyo, with_islands, 4, 20, max_span_km=120)
    assert ns == ew == 120 and center == tokyo
    stop = ResolvedStop(0, "Tokyo", "Tokyo", "osm_R1543125", tokyo, 0, with_islands)
    bubbles, areas = cover_stop(stop, 0, ["museums"], config)
    assert len(bubbles) <= config.search.max_bubbles_per_stop and len(areas) == len(bubbles)
    assert stop.area_bounds is not None and stop.area_bounds[0].lat > 34  # the islands are out of scope


def test_value_balanced_clusters_split_heavy_areas_and_keep_light_ones_together():
    heavy = [LatLng(41.38, 2.10 + i * 0.01) for i in range(4)]
    light = [LatLng(41.38, 2.40 + i * 0.01) for i in range(4)]
    labels = geo.value_balanced_clusters(heavy + light, [10, 10, 10, 10, 1, 1, 1, 1], k=3)
    assert labels == geo.value_balanced_clusters(heavy + light, [10, 10, 10, 10, 1, 1, 1, 1], k=3)
    assert len(set(labels[:4])) == 2  # the heavy area is split in two
    assert len(set(labels[4:])) == 1 and labels[4] not in labels[:4]  # the light one stays whole


def test_places_outside_the_city_bounds_are_dropped_even_inside_the_wider_circle(config):
    from recommendation_system.domain import Place, ResolvedStop
    from recommendation_system.search.common import cover_stop, stop_locator

    stop = ResolvedStop(0, "Barcelona", "Barcelona", "id", LatLng(41.3874, 2.1686), 0, BARCELONA_VIEWPORT)
    bubbles, _ = cover_stop(stop, 0, ["museums"], config)
    locate = stop_locator(stop, bubbles, config)

    def place(lat: float, lng: float) -> Place:
        return Place(id=f"{lat},{lng}", name="p", location=LatLng(lat, lng))

    badalona = place(41.4497, 2.2462)  # the next city over: past the viewport's east edge
    assert geo.haversine_km(stop.location, badalona.location) < stop.radius_km  # the old circle kept it
    assert locate(badalona) is None
    assert locate(place(41.4036, 2.1744)) is not None  # Sagrada Família
    assert locate(place(41.3634, 2.1658)) is not None  # Montjuïc Castle


def test_fast_route_lookup_matches_projecting_onto_the_whole_route():
    import random

    from recommendation_system.domain import Route, RouteLeg
    from recommendation_system.search.road_trip import RouteFrame

    # A long, bending road (Dallas toward Durango and back down), sampled every ~5 km.
    corners = [LatLng(32.78, -96.80), LatLng(35.22, -101.83), LatLng(35.69, -105.94), LatLng(37.28, -107.88)]
    line = []
    for a, b in zip(corners, corners[1:]):
        steps = int(geo.haversine_km(a, b) / 5)
        line += [LatLng(a.lat + (b.lat - a.lat) * s / steps, a.lng + (b.lng - a.lng) * s / steps) for s in range(steps)]
    line.append(corners[-1])
    total = geo.cumulative_km(line)[-1]
    frame = RouteFrame.build(Route(line, [RouteLeg(total, total)]), 2)
    rng = random.Random(7)
    for _ in range(200):
        on_road = line[rng.randrange(len(line))]
        point = geo.offset_km(on_road, rng.uniform(-20, 20), rng.uniform(-20, 20))
        fast = frame.locate(point)
        full = geo.project_onto_route(point, frame.line, frame.cum)
        assert fast == pytest.approx((full[0], full[1] * frame.road_per_line_km), abs=1e-6)


def test_scenic_routing_picks_the_leg_with_more_to_see_within_the_time_limit(config):
    import asyncio

    from recommendation_system.domain import Place
    from recommendation_system.search.road_trip import _scenic_leg
    from recommendation_system.tests.fakes.places import FakePlacesClient, bowed_route, straight_line_route

    a, b = LatLng(32.78, -96.80), LatLng(35.22, -101.83)
    fast = straight_line_route([a, b], config)
    pretty = bowed_route(a, b, 40, 80, config)  # ~20% slower, through canyon country
    crawl = bowed_route(a, b, -60, 50, config)  # far too slow, however pretty

    class Client(FakePlacesClient):
        async def compute_leg_routes(self, origin, destination, *, alternatives=False, avoid_highways=False):
            self.request_count += 1
            return [crawl] if avoid_highways else [fast, pretty]

        async def search_landmarks(self, center, radius_km):
            self.request_count += 1
            from recommendation_system.search.road_trip import RouteFrame
            on_pretty = RouteFrame.build(pretty, 2).locate(center)[0] < 5
            return [Place(id=f"{center.lat:.3f}", name="canyon", location=center, types=("natural_feature",),
                          primary_type="natural_feature", notability=40)] if on_pretty else []

    route, sampled = asyncio.run(_scenic_leg(Client(config), a, b, 15, config))
    assert route is pretty
    assert sampled and all(places for _, places in sampled)  # its sightings are kept as route stops


def test_late_landmark_searches_get_a_grace_period_but_other_searches_are_dropped():
    import asyncio

    from recommendation_system.domain import Place, SearchArea
    from recommendation_system.search.common import run_searches

    class SlowClient:
        request_count = 0

        async def search_landmarks(self, center, radius_km):
            await asyncio.sleep(0.15)
            return [Place(id="wd_1", name="Colosseum", location=center)]

        async def search_nearby(self, center, radius_km, included_types):
            await asyncio.sleep(0.15 if included_types == ["museum"] else 0)
            return [Place(id=f"osm_{included_types[0]}", name="x", location=center)]

    here = LatLng(41.89, 12.49)
    areas = [SearchArea(here, 5, [], "stop:0", "landmarks", landmarks=True),
             SearchArea(here, 5, ["museum"], "stop:0", "slow activities"),
             SearchArea(here, 5, ["restaurant"], "stop:0", "fast meals")]
    results = asyncio.run(run_searches(SlowClient(), areas, deadline_s=0.05, landmark_grace_s=0.5))
    assert [area.label for area, _ in results] == ["landmarks", "fast meals"]
