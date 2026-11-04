import asyncio

import pytest

from recommendation_system import geo
from recommendation_system.domain import LatLng, ResolvedStop
from recommendation_system.search.round_trip import (
    best_tour,
    closing_separation,
    plan_round_trip,
    return_overlap,
    share_overlapping_roads,
    tour_km,
    viable_anchors,
)
from recommendation_system.domain import Candidate, Place
from recommendation_system.tests.fakes.places import FakePlacesClient

CITIES = {
    "Dallas": (32.7767, -96.797), "Amarillo": (35.222, -101.8313), "Albuquerque": (35.0844, -106.6504),
    "Durango": (37.2753, -107.8801), "Denver": (39.7392, -104.9903), "Phoenix": (33.4484, -112.074),
    "Chicago": (41.8781, -87.6298), "Indianapolis": (39.7684, -86.1581), "Nashville": (36.1627, -86.7816),
    "Atlanta": (33.749, -84.388),
}


def stops(*names: str) -> list[ResolvedStop]:
    return [ResolvedStop(index=i, query=n, name=n, place_id=n, location=LatLng(*CITIES[n]), radius_km=10)
            for i, n in enumerate(names)]


def plan(config, *names, client=None):
    return asyncio.run(plan_round_trip(stops(*names), client or FakePlacesClient(config), config))


class NoDestinations(FakePlacesClient):
    async def search_destinations(self, center, radius_km):
        self.request_count += 1
        return []


def test_the_best_tour_visits_places_in_the_shortest_loop():
    pts = [s.location for s in stops("Dallas", "Albuquerque", "Atlanta", "Denver", "Nashville")]
    order = best_tour(pts, 7)
    assert tour_km(pts, order) <= min(tour_km(pts, o) for o in ([1, 2, 3, 4], [4, 3, 2, 1], [1, 3, 2, 4], [2, 1, 4, 3]))


def test_a_triangle_is_circular_and_places_in_a_line_are_not():
    def sep(*names):
        pts = [s.location for s in stops(*names)]
        return closing_separation(pts)
    assert sep("Dallas", "Albuquerque", "Denver") > 0.2  # the way back bows well away from the way out
    assert sep("Dallas", "Amarillo", "Albuquerque", "Durango") < 0.12  # out and back along one road
    assert sep("Dallas", "Durango") == pytest.approx(0, abs=0.02)  # one place: the way out is the way back


def test_places_that_form_a_circle_are_driven_round_without_adding_anything(config):
    client = FakePlacesClient(config)
    result = asyncio.run(plan_round_trip(stops("Dallas", "Albuquerque", "Denver"), client, config))
    assert result.mode == "loop" and result.order == [0, 1, 2, 0] and result.spots == [1, 2]
    assert len(result.stops) == 3 and client.request_count == 0  # no search needed


def test_the_travelers_order_is_reordered_only_when_a_clearly_shorter_loop_exists(config):
    near_best = plan(config, "Chicago", "Nashville", "Atlanta", "Indianapolis")
    assert near_best.order == [0, 1, 2, 3, 0]  # already the shortest loop: kept
    crossed = plan(config, "Chicago", "Atlanta", "Indianapolis", "Nashville")
    assert crossed.mode == "loop" and crossed.order != [0, 1, 2, 3, 0]  # the crossing order is untangled
    pts = [s.location for s in stops("Chicago", "Atlanta", "Indianapolis", "Nashville")]
    assert tour_km(pts, crossed.order[1:-1]) < tour_km(pts, [1, 2, 3])


def test_one_place_gets_a_return_through_a_city_worth_a_trip_of_its_own(config):
    result = plan(config, "Dallas", "Durango")
    assert result.mode == "anchor" and result.order == [0, 1, 2, 0]
    anchor = result.stops[2]
    assert anchor.name not in ("Dallas", "Durango")
    # worth a trip: the fake only lists places with real fame, and its county and small museum are dropped
    assert anchor.name in {"Albuquerque", "Santa Fe", "Oklahoma City", "Lubbock", "Amarillo", "Carlsbad Caverns National Park"}


def test_small_places_and_regions_are_never_return_anchors(config):
    client = FakePlacesClient(config)
    found = asyncio.run(client.search_destinations(LatLng(35.0, -102.0), 600))
    names = {p.name for p in found}
    assert "Bernalillo County" not in names and "Old Route 66 Museum" not in names
    ranked = viable_anchors(found, LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"]), [], config)
    assert ranked and all(p.notability >= config.road_trip.round_trip.min_notability for _, p in ranked)


def test_an_anchor_has_to_be_off_the_straight_line_between_the_ends(config):
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])

    def city(name: str, lat: float, lng: float, links: int = 100) -> Place:
        return Place(id=f"wd_{name}", name=name, location=LatLng(lat, lng), notability=links, primary_type="city",
                     types=("city",))

    ranked = [p.name for _, p in viable_anchors(
        [city("Amarillo", *CITIES["Amarillo"]),        # on the road home already: not a different road
         city("Lubbock", 33.5779, -101.8552),          # only 125 km off an 1,125 km road: too close to be distinct
         city("Phoenix", *CITIES["Phoenix"]),          # a long way round
         city("Oklahoma City", 35.4676, -97.5164),     # 239 km off, barely longer: a distinct way home
         city("Tiny Town", 35.4676, -97.5164, links=5)],  # off the road but not worth a trip of its own
        turn, home, [], config)]
    assert ranked == ["Oklahoma City"]


def test_no_anchor_keeps_the_same_road_and_says_so(config):
    result = plan(config, "Dallas", "Durango", client=NoDestinations(config))
    assert result.mode == "same_road" and result.order == [0, 1, 0]
    assert result.notes and "same road" in result.notes[0]


def test_a_failed_anchor_search_falls_back_to_the_same_road(config):
    class Broken(FakePlacesClient):
        async def search_destinations(self, center, radius_km):
            raise RuntimeError("Wikidata is down")
    assert plan(config, "Dallas", "Durango", client=Broken(config)).mode == "same_road"


def drive(*legs):
    """A route through points at 2 km spacing, as the router returns it, with its legs."""
    from recommendation_system.domain import Route, RouteLeg
    polyline, route_legs = [], []
    for a, b in zip(legs, legs[1:]):
        km = geo.haversine_km(LatLng(*a), LatLng(*b))
        steps = max(1, round(km / 2))
        polyline += [LatLng(a[0] + (b[0] - a[0]) * i / steps, a[1] + (b[1] - a[1]) * i / steps)
                     for i in range(steps + (0 if polyline else 1))][(1 if polyline else 0):]
        route_legs.append(RouteLeg(distance_km=km, duration_min=km / 1.5))
    return Route(polyline=polyline, legs=route_legs)


def on_road(name, lat, lng, links):
    place = Place(id=name, name=name, location=LatLng(lat, lng), notability=links)
    return Candidate(place, "landmark", "route", area_radius_km=15.0)


def test_a_place_beside_a_road_driven_twice_is_found_on_both_passes():
    from recommendation_system.search.route_frame import RouteFrame
    out_and_back = RouteFrame.build(drive((35.0, -100.0), (35.0, -90.0), (35.0, -100.0)), 2.0)
    passes = out_and_back.occurrences(LatLng(35.05, -95.0), 15, 60)
    assert len(passes) == 2 and passes[1][1] - passes[0][1] > 800  # once going, once coming back
    loop = RouteFrame.build(drive((35.0, -100.0), (35.0, -90.0), (38.0, -95.0), (35.0, -100.0)), 2.0)
    assert len(loop.occurrences(LatLng(35.05, -95.0), 15, 60)) == 1  # a real loop: the roads don't meet there
    assert len(loop.occurrences(LatLng(36.5, -92.5), 15, 60)) == 1  # on the loop's far side, once


def test_places_by_a_road_driven_twice_are_shared_between_the_way_out_and_the_way_back():
    from recommendation_system.search.route_frame import RouteFrame
    frame = RouteFrame.build(drive((35.0, -100.0), (35.0, -90.0), (35.0, -100.0)), 2.0)
    cands = [on_road("a", 35.05, -98.0, 90), on_road("b", 35.05, -96.0, 80), on_road("c", 35.05, -94.0, 70),
             on_road("d", 35.05, -92.0, 60)]
    for c in cands:  # as found by the search: all on whichever pass was nearest, the way out
        c.along_route_km = frame.locate(c.place.location)[1]
    turn = frame.cum[-1] * frame.road_per_line_km / 2
    moved = share_overlapping_roads(cands, frame, 15.0, 60.0)
    out = {c.place.name for c in cands if (c.along_route_km or 0) < turn}
    back = {c.place.name for c in cands if (c.along_route_km or 0) > turn}
    assert out == {"a", "c"} and back == {"b", "d"} and moved == 2  # best first, alternately
    assert all(c.leg_index == (0 if c.place.name in out else 1) for c in cands)  # and tagged with its own leg


def test_a_loop_keeps_every_place_where_it_is_and_must_visits_are_never_moved():
    from recommendation_system.search.route_frame import RouteFrame
    frame = RouteFrame.build(drive((35.0, -100.0), (35.0, -90.0), (38.0, -95.0), (35.0, -100.0)), 2.0)
    cands = [on_road("east", 35.05, -93.0, 90), on_road("north", 37.0, -92.5, 80)]
    before = [c.along_route_km for c in cands]
    assert share_overlapping_roads(cands, frame, 15.0, 60.0) == 0 and [c.along_route_km for c in cands] == before
    out_and_back = RouteFrame.build(drive((35.0, -100.0), (35.0, -90.0), (35.0, -100.0)), 2.0)
    must = on_road("must", 35.05, -95.0, 99)
    must.must_visit = True
    must.along_route_km = 480.0
    share_overlapping_roads([must], out_and_back, 15.0, 60.0)
    assert must.along_route_km == 480.0


def test_the_stretch_into_town_shared_by_the_way_out_and_the_way_home_is_shared_too():
    """A trip out by one road and home by another that joins the first near home: the shared stretch has two passes."""
    from recommendation_system.search.route_frame import RouteFrame
    frame = RouteFrame.build(drive((35.0, -100.0), (35.0, -92.0), (38.0, -92.0), (38.0, -96.0), (35.0, -96.0),
                                   (35.0, -100.0)), 2.0)
    shared = LatLng(35.05, -98.0)  # on the road out, and again on the way home
    assert len(frame.occurrences(shared, 15, 60)) == 2
    assert len(frame.occurrences(LatLng(36.5, -92.05), 15, 60)) == 1  # only on the way out


def test_when_the_wide_search_finds_nothing_distinct_a_search_on_each_side_of_the_road_is_made(config):
    calls = []

    class SidesOnly(FakePlacesClient):
        """Answers only for circles away from the road home: nothing on it that makes a different way."""
        async def search_destinations(self, center, radius_km):
            self.request_count += 1
            calls.append((center, radius_km))
            line_mid = LatLng((CITIES["Durango"][0] + CITIES["Dallas"][0]) / 2, (CITIES["Durango"][1] + CITIES["Dallas"][1]) / 2)
            if geo.haversine_km(center, line_mid) < 100:
                return []
            return await super().search_destinations(center, radius_km)

    result = plan(config, "Dallas", "Durango", client=SidesOnly(config))
    assert result.mode == "anchor"
    assert len(calls) == 3  # the wide one, then one each side
    assert result.stops[2].name in {"Oklahoma City", "Albuquerque", "Carlsbad Caverns National Park"}


def test_the_sideways_circles_lie_either_side_of_the_road_and_are_smaller_than_the_wide_one():
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])
    from recommendation_system.search.round_trip import cross_and_along, sideways_centers
    direct = geo.haversine_km(turn, home)
    (north_side, r1), (south_side, r2) = sideways_centers(turn, home, direct)
    assert r1 == r2 and r1 <= 250
    off_a, along_a = cross_and_along(north_side, turn, home)
    off_b, along_b = cross_and_along(south_side, turn, home)
    assert off_a > 100 and off_b > 100 and abs(along_a - 0.5) < 0.1 and abs(along_b - 0.5) < 0.1
    assert north_side.lat > south_side.lat  # opposite sides of the road


def _anchor_candidates(config, **overrides):
    """A city 239 km off the road home from Durango to Dallas, with whatever the test gives it."""
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])
    spec = dict(name="Smallville", location=LatLng(35.4676, -97.5164), notability=50, primary_type="city",
                types=("city",), population=60_000, summary="city in Oklahoma, United States")
    spec.update(overrides)
    extra = spec.pop("extra", [])
    city = Place(id="wd_small", **spec)
    return [name for _, p in viable_anchors([city, *extra], turn, home, [], config) for name in [p.name]
            if p.name == "Smallville"]


def test_a_small_city_with_nothing_to_do_is_not_worth_routing_home_through(config):
    assert _anchor_candidates(config) == []  # 60,000 people, 50 editions, nothing near: skip it


def test_a_small_city_is_chosen_for_a_historic_center_a_park_or_sight_nearby_or_its_own_fame(config):
    assert _anchor_candidates(config, summary="historic city in Oklahoma, United States") == ["Smallville"]
    assert _anchor_candidates(config, summary="medieval walled town in France") == ["Smallville"]
    park = Place(id="wd_park", name="Big Park", location=LatLng(35.55, -97.40), notability=60,
                 primary_type="national_park", types=("national_park",))
    assert _anchor_candidates(config, extra=[park]) == ["Smallville"]  # a national park 15 km away
    far_park = Place(id="wd_far", name="Far Park", location=LatLng(36.5, -96.0), notability=60,
                     primary_type="national_park", types=("national_park",))
    assert _anchor_candidates(config, extra=[far_park]) == []  # 150 km away is not "nearby"
    assert _anchor_candidates(config, notability=95) == ["Smallville"]  # famous enough on its own


def test_a_larger_city_is_chosen_without_needing_a_reason(config):
    assert _anchor_candidates(config, population=400_000) == ["Smallville"]
    assert _anchor_candidates(config, population=249_000) == []  # just under the line: needs a reason


def test_a_park_or_attraction_is_always_worth_the_trip(config):
    assert _anchor_candidates(config, primary_type="national_park", types=("national_park",), population=None,
                              summary="national park in Oklahoma") == ["Smallville"]


def test_the_fake_cities_have_populations_so_the_rule_applies_to_them_too(config):
    found = {p.name: p for p in asyncio.run(FakePlacesClient(config).search_destinations(LatLng(36.0, -101.0), 900))}
    assert found["Albuquerque"].population == 560_000
    ranked = [p.name for _, p in viable_anchors(list(found.values()), LatLng(*CITIES["Durango"]),
                                                LatLng(*CITIES["Dallas"]), [], config)]
    assert "Manhattan (Kansas)" not in ranked  # 54,000 people, nothing near: not a place to go home through


def test_a_park_needs_less_fame_than_a_city_to_be_worth_the_trip(config):
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])
    at = LatLng(35.4676, -97.5164)
    park = Place(id="wd_p", name="Small Park", location=at, notability=32, primary_type="national_park",
                 types=("national_park",))
    city = Place(id="wd_c", name="Mid City", location=at, notability=32, primary_type="city", types=("city",),
                 population=900_000)
    assert [p.name for _, p in viable_anchors([park], turn, home, [], config)] == ["Small Park"]
    assert viable_anchors([city], turn, home, [], config) == []  # 32 editions is a park's bar, not a city's


EUROPE = {"Paris": (48.8566, 2.3522), "Rome": (41.9028, 12.4964), "Barcelona": (41.3874, 2.1686),
          "Lyon": (45.764, 4.8357), "Milan": (45.4642, 9.19)}


def europe(*names):
    return [ResolvedStop(index=i, query=n, name=n, place_id=n, location=LatLng(*EUROPE[n]), radius_km=10)
            for i, n in enumerate(names)]


def with_outside_search(config, on: bool):
    rt = config.road_trip.round_trip.model_copy(update={"search_outside_stored_regions": on})
    return config.model_copy(update={"road_trip": config.road_trip.model_copy(update={"round_trip": rt})})


def searches(client):
    return [c for c in client.calls if c[0] == "search_destinations"]


def test_outside_the_stored_regions_a_round_trip_comes_home_the_same_route_without_searching(config):
    client = FakePlacesClient(config)
    result = asyncio.run(plan_round_trip(europe("Paris", "Rome"), client, config))
    assert result.mode == "same_route" and result.order == [0, 1, 0] and len(result.stops) == 2
    assert searches(client) == [] and client.request_count == 0
    assert "no list of places worth a trip" in result.notes[0]


def test_outside_the_stored_regions_several_places_stay_in_the_order_given(config):
    client = FakePlacesClient(config)
    # Paris, Rome, Barcelona, Milan: a crossing order that the best loop would untangle. Not here: as listed.
    result = asyncio.run(plan_round_trip(europe("Paris", "Rome", "Barcelona", "Milan"), client, config))
    assert result.mode == "as_listed" and result.order == [0, 1, 2, 3, 0] and searches(client) == []


def test_a_trip_that_starts_in_the_united_states_but_ends_outside_it_is_not_covered(config):
    client = FakePlacesClient(config)
    mixed = stops("Dallas") + [ResolvedStop(index=1, query="Paris", name="Paris", place_id="p",
                                            location=LatLng(*EUROPE["Paris"]), radius_km=10)]
    assert asyncio.run(plan_round_trip(mixed, client, config)).mode == "same_route"


def test_the_flag_turns_the_live_search_back_on_outside_the_stored_regions(config):
    client = FakePlacesClient(config)
    on = with_outside_search(config, True)
    result = asyncio.run(plan_round_trip(europe("Paris", "Rome"), client, on))
    assert searches(client) and result.mode in ("anchor", "same_road")  # searched, as in the stored regions
    assert not any("no list of places worth a trip" in n for n in result.notes)


def test_inside_the_stored_regions_the_flag_makes_no_difference(config):
    for flag in (False, True):
        client = FakePlacesClient(config)
        result = asyncio.run(plan_round_trip(stops("Dallas", "Durango"), client, with_outside_search(config, flag)))
        assert result.mode == "anchor"


def destination(config, days, hours=6, name="Dallas", client=None):
    from recommendation_system.search.round_trip import choose_trip_destination
    origin = stops(name)[0]
    return asyncio.run(choose_trip_destination(origin, days, hours, client or FakePlacesClient(config), config))


def test_a_round_trip_with_no_destination_gets_a_city_or_park_worth_the_trip(config):
    place = destination(config, days=10)
    assert place is not None and place.name != "Dallas"
    distance = geo.haversine_km(LatLng(*CITIES["Dallas"]), place.location)
    assert 245 <= distance <= 700  # not next door, and within what the days allow
    assert place.notability >= 40 and (place.population or 0) >= 250_000 or place.primary_type == "national_park"


def test_more_days_reach_further_and_fewer_days_stay_closer(config):
    near = destination(config, days=6)
    far = destination(config, days=16, hours=8)
    origin = LatLng(*CITIES["Dallas"])
    assert near is not None and far is not None
    assert geo.haversine_km(origin, near.location) < geo.haversine_km(origin, far.location) + 1


def test_a_trip_too_short_for_anywhere_worth_going_has_no_destination(config):
    assert destination(config, days=4, hours=4) is None


def test_no_destination_is_chosen_where_there_is_no_list_unless_searching_is_on(config):
    from recommendation_system.search.round_trip import choose_trip_destination
    origin = europe("Paris")[0]
    client = FakePlacesClient(config)
    assert asyncio.run(choose_trip_destination(origin, 10, 6, client, config)) is None
    assert searches(client) == []
    on = with_outside_search(config, True)
    asyncio.run(choose_trip_destination(origin, 10, 6, client, on))
    assert searches(client)


def test_the_way_home_has_to_head_home_not_further_away(config):
    """Durango is 1,125 km from Dallas. An anchor can't be more than 10% further out than that, however well it scores."""
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])
    direct = geo.haversine_km(turn, home)
    # everything else lenient, so only the heading-home rule decides
    lenient_rt = config.road_trip.round_trip.model_copy(update={
        "max_return_ratio": 5.0, "min_offset_km": 1.0, "min_offset_ratio": 0.0, "min_along_ratio": 0.0})
    lenient = config.model_copy(update={"road_trip": config.road_trip.model_copy(update={"round_trip": lenient_rt})})

    def city(name, lat, lng):
        return Place(id=f"wd_{name}", name=name, location=LatLng(lat, lng), notability=150, primary_type="city",
                     types=("city",), population=900_000)

    closer = city("Closer", 35.0, -100.0)                    # well on the way home
    barely_further = city("Barely further", 40.5, -106.0)    # a little past Durango's own distance (+5.5%)
    too_far = city("Too far", 45.0, -108.0)                  # more than 10% further than the destination
    assert geo.haversine_km(closer.location, home) < direct
    assert direct < geo.haversine_km(barely_further.location, home) <= 1.10 * direct
    assert geo.haversine_km(too_far.location, home) > 1.10 * direct
    ranked = [p.name for _, p in viable_anchors([closer, barely_further, too_far], turn, home, [], lenient)]
    assert "Closer" in ranked and "Barely further" in ranked and "Too far" not in ranked
    # and the limit is the config's: allow anything and the far one comes back
    loose = lenient_rt.model_copy(update={"max_farther_than_destination": 5.0})
    wide = config.model_copy(update={"road_trip": config.road_trip.model_copy(update={"round_trip": loose})})
    assert "Too far" in [p.name for _, p in viable_anchors([closer, too_far], turn, home, [], wide)]


def test_every_real_anchor_the_stored_list_picks_heads_home():
    from recommendation_system.config import get_recommender_config
    from recommendation_system.places.destinations import read_bundled
    config = get_recommender_config()
    data = read_bundled()
    if data is None:
        pytest.skip("no bundled destination list")
    trips = {"Durango": "Dallas", "Yellowstone": "West Lafayette", "San Diego": "Seattle", "Miami": "Boston"}
    coords = {"Durango": (37.2753, -107.8801), "Dallas": (32.7767, -96.797), "Yellowstone": (44.428, -110.5885),
              "West Lafayette": (40.4259, -86.9081), "San Diego": (32.7157, -117.1611), "Seattle": (47.6062, -122.3321),
              "Miami": (25.7617, -80.1918), "Boston": (42.3601, -71.0589)}
    for turn_name, home_name in trips.items():
        turn, home = LatLng(*coords[turn_name]), LatLng(*coords[home_name])
        mid = LatLng((turn.lat + home.lat) / 2, (turn.lng + home.lng) / 2)
        ranked = viable_anchors(data.near(mid, 500), turn, home, [turn, home], config)
        direct = geo.haversine_km(turn, home)
        assert all(geo.haversine_km(p.location, home) <= 1.10 * direct for _, p in ranked), turn_name


def test_an_anchor_beside_the_road_actually_driven_out_is_no_different_way_home(config):
    # The road out from Dallas to Durango bows north through Oklahoma City: a city on it is off the straight line,
    # but going home through it is going home the same way.
    turn, home = LatLng(*CITIES["Durango"]), LatLng(*CITIES["Dallas"])
    okc = Place(id="wd_okc", name="Oklahoma City", location=LatLng(35.4676, -97.5164), notability=100,
                primary_type="city", types=("city",))
    straight_only = viable_anchors([okc], turn, home, [], config)
    assert [p.name for _, p in straight_only] == ["Oklahoma City"]
    road_out = drive(CITIES["Dallas"], (35.4676, -97.5164), CITIES["Durango"]).polyline
    assert viable_anchors([okc], turn, home, [], config, outbound=road_out) == []


def test_how_much_of_the_way_home_retraces_the_way_out():
    out = drive(CITIES["Dallas"], CITIES["Amarillo"], CITIES["Durango"]).polyline
    same = list(reversed(out))
    assert return_overlap(same, out, 8) > 0.95
    other = drive(CITIES["Durango"], CITIES["Albuquerque"], (33.5, -99.0), CITIES["Dallas"]).polyline
    assert return_overlap(other, out, 8) < 0.35


def test_an_anchor_whose_road_home_retraces_the_road_out_is_passed_over(config):
    """The router may take the way home through an anchor back onto the road out (a highway is a highway): the routed
    way home is checked, and an anchor that mostly retraces it is not used."""

    class Retracing(FakePlacesClient):
        async def compute_route(self, stops):
            if len(stops) == 3:  # the way home through the anchor: the router sends it back along the road out
                return drive((stops[0].lat, stops[0].lng), CITIES["Amarillo"], (stops[2].lat, stops[2].lng))
            return drive(*((p.lat, p.lng) for p in [stops[0], LatLng(*CITIES["Amarillo"]), stops[-1]]))

    retracing = plan(config, "Dallas", "Durango", client=Retracing(config))
    assert retracing.mode == "same_road"
    assert plan(config, "Dallas", "Durango").mode == "anchor"  # the same trip, routed home a different way


def test_a_place_rated_in_the_stored_list_is_judged_by_its_rating(config):
    """A ski town of 5,000 with 45 Wikipedia editions is under the live search's bars, but the stored list kept it for
    what draws people there: it is worth a trip, and a gateway to a park counts as a sight close by."""
    from recommendation_system.search.round_trip import draws_people, fame_points, famous_enough
    town = Place(id="wd_Q1", name="Telluride", location=LatLng(37.94, -107.81), types=("city",), primary_type="city",
                 notability=45, population=2_600, tier="town", worth_score=42.0, worth_reason="Ski town")
    gateway = Place(id="wd_Q2", name="Moab", location=LatLng(38.57, -109.55), types=("city",), primary_type="city",
                    notability=53, population=5_400, tier="town", worth_score=38.0,
                    worth_reason="Gateway to Arches National Park")
    unrated = Place(id="wd_Q3", name="Plainville", location=LatLng(39.0, -99.3), types=("city",), primary_type="city",
                    notability=35, population=8_000)
    assert famous_enough(town, config) and draws_people(town, [], config) == (True, False)
    assert draws_people(gateway, [], config) == (True, True)
    assert not famous_enough(unrated, config)
    assert fame_points(town) == 42.0 / 20
