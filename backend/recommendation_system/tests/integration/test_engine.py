import asyncio
from datetime import date, datetime, timezone

import pytest

from app.errors import LocationNotAnArea, LocationNotFound, TripTooShort
from recommendation_system import engine
from recommendation_system.domain import LatLng, ResolvedStop, SearchPool
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.tests.fakes.places import STADIUM_ID, FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, client, config, pool=None):
    return asyncio.run(engine.generate(request, client, config, pool=pool, now=NOW))


def test_destination_trip_end_to_end(config, fake_client):
    req = make_request(preferences={"styles": ["sightseeing", "museums"], "pace": "moderate"})
    result = run(req, fake_client, config)

    assert [d.date for d in result.days] == [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)]
    assert all(d.kind == "explore" for d in result.days)
    for day in result.days:
        visits = [a for a in day.activities if not a.is_meal]
        assert len(visits) == config.pace["moderate"].activities_per_day
        assert sum(a.is_meal for a in day.activities) == 3
    scheduled = [r for r in result.recommendations if r.status == "scheduled"]
    meal_categories = set(config.meals.categories)
    assert all(r.score >= config.scoring.threshold for r in scheduled if r.category not in meal_categories)
    assert all(r.score >= config.meal_scoring.threshold for r in scheduled if r.category in meal_categories)
    # The landmark search puts the city's headline sights in the pool, and they get scheduled.
    names = {r.name for r in scheduled}
    assert {"Sagrada Família", "Park Güell", "Casa Batlló"} <= names
    assert result.counts.total == len(result.recommendations)
    assert result.counts.scheduled == len(scheduled)
    assert result.places_requests == fake_client.request_count


def test_unscheduled_places_share_the_scheduled_shape(config, fake_client):
    result = run(make_request(), fake_client, config)
    statuses = {r.status for r in result.recommendations}
    assert {"scheduled", "suggested"} <= statuses
    shapes = {frozenset(r.model_dump(by_alias=True)) for r in result.recommendations}
    assert len(shapes) == 1


def test_whole_city_is_covered_by_bubbles(config, fake_client):
    result = run(make_request(), fake_client, config)
    nearby = [c for c in fake_client.calls if c[0] == "search_nearby"]
    centers = {(round(args[0].lat, 4), round(args[0].lng, 4)) for _, args in nearby}
    assert len(centers) == result.stops[0].bubbles > 1
    assert len(nearby) == 2 * len(centers)  # one activity + one meal search per bubble
    landmark_searches = sum(c[0] == "search_landmarks" for c in fake_client.calls)
    assert landmark_searches >= 1
    # Landmark searches are 10 km circles (Wikipedia's geosearch limit) laid over the whole covered area.
    assert all(args[1] == config.search.landmark_radius_km for kind, args in fake_client.calls
               if kind == "search_landmarks")
    # Every bubble is searched; nothing is dropped to fit a budget.
    assert fake_client.request_count == 1 + landmark_searches + 2 * len(centers)  # + place details
    assert all(r.bubble_index is not None for r in result.recommendations)


def test_road_trip_end_to_end(config, fake_client):
    result = run(road_trip_request(), fake_client, config)  # Dallas -> Grand Canyon -> Yosemite, 10 days
    dates = [d.date for d in result.days]
    assert len(dates) == 10 and dates == sorted(dates) and len(set(dates)) == 10
    # The origin is where the drive starts; the stopping spot in between gets a day; the drive is the rest.
    assert result.stops[0].days == 0
    assert result.stops[1].days >= 1
    drive_days = [d for d in result.days if d.kind == "transit"]
    assert sum(l.transit_days for l in result.legs) == len(drive_days)
    # Driving days follow the route in order, without gaps or backtracking.
    spans = [(d.route_from_km, d.route_to_km) for d in drive_days]
    assert spans[0][0] == 0 and all(a[1] == pytest.approx(b[0], abs=0.2) for a, b in zip(spans, spans[1:]))
    assert spans[-1][1] == pytest.approx(sum(l.distance_km for l in result.legs), abs=0.5)
    assert all(d.drive_minutes <= config.road_trip.max_drive_hours_per_day * 60 for d in drive_days)


def test_driving_days_stop_along_the_way_in_route_order(config, fake_client):
    result = run(road_trip_request(), fake_client, config)
    by_id = {r.place_id: r for r in result.recommendations}
    every = config.road_trip.stop_every_min["some"]
    for day in [d for d in result.days if d.kind == "transit"]:
        stops = [by_id[a.place_id] for a in day.activities if not a.is_meal and a.place_id]
        on_road = [s for s in stops if s.segment == "route"]
        assert len(on_road) <= max(1, round(day.drive_minutes / every))  # at most one per window of driving
        assert all(s.score >= config.road_trip.min_stop_score for s in on_road)  # no filler stops
        along = [s.along_route_km for s in on_road]
        assert along == sorted(along)  # visited in the order we drive past them
        assert all(day.route_from_km - 1 <= km <= day.route_to_km + 1 for km in along)
        assert all(s.detour_km <= config.off_path.road_trip.default_km for s in on_road)
        assert sum(a.is_meal for a in day.activities) == 3  # breakfast, lunch, dinner


def test_stop_frequency_sets_how_often_the_drive_stops(config):
    def road_stops(frequency: str) -> int:
        request = road_trip_request(preferences={"styles": ["nature", "sightseeing"], "stopFrequency": frequency})
        result = run(request, FakePlacesClient(config), config)
        return sum(1 for d in result.days if d.kind == "transit" for a in d.activities
                   if not a.is_meal and a.place_id and a.place_id in
                   {r.place_id for r in result.recommendations if r.segment == "route"})
    # A maximum, not a quota: "many" only adds stops where there's something good enough.
    assert road_stops("few") < road_stops("some") <= road_stops("many")


def test_a_wider_detour_finds_places_further_off_the_road(config):
    narrow = run(road_trip_request(), FakePlacesClient(config), config)
    wide = run(road_trip_request(preferences={"styles": ["nature", "sightseeing"], "detourKm": 30}),
               FakePlacesClient(config), config)
    assert max(r.detour_km for r in narrow.recommendations if r.segment == "route") <= 15
    assert max(r.detour_km for r in wide.recommendations if r.segment == "route") > 15


def test_destination_off_path_distance_covers_the_surroundings(config):
    styles = {"styles": ["museums", "food", "sightseeing"], "pace": "moderate"}
    city = run(make_request(preferences=styles), FakePlacesClient(config), config)
    around = run(make_request(preferences={**styles, "detourKm": 20}), FakePlacesClient(config), config)
    # The area is the city's own bounds plus 20 km on every side, and places out there make the pool.
    assert around.stops[0].radius_km == pytest.approx(city.stops[0].radius_km + 20 * 2 ** 0.5, abs=1)
    furthest = lambda result: max(r.distance_from_center_km or 0 for r in result.recommendations)
    assert furthest(around) > furthest(city) + 10


def test_off_path_distance_is_bounded_per_trip_type(config):
    with pytest.raises(ValueError, match="between 0 and 30 km for a destination trip"):
        make_request(preferences={"detourKm": 31})
    with pytest.raises(ValueError, match="between 1 and 50 km for a road trip"):
        road_trip_request(preferences={"detourKm": 0})
    with pytest.raises(ValueError, match="between 1 and 50 km for a road trip"):
        road_trip_request(preferences={"detourKm": 500})
    assert make_request(preferences={"detourKm": 0}).preferences.detour_km == 0
    assert road_trip_request(preferences={"detourKm": 50}).preferences.detour_km == 50


def test_round_trip_adds_a_leg_home(config, fake_client):
    result = run(road_trip_request(roundTrip=True, endDate="2026-11-16"), fake_client, config)
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 2), (2, 0)]
    assert result.days[-1].kind == "transit"  # the trip ends driving home
    assert result.stops[1].days >= 1 and result.stops[2].days >= 1  # the far end is a stopping spot too


def test_every_added_location_needs_a_night(config, fake_client):
    with pytest.raises(TripTooShort):  # the drive fits in 14 days, but not with a night at each of the stops
        run(road_trip_request(roundTrip=True, endDate="2026-11-13"), fake_client, config)


def test_every_added_location_is_a_stay(config, fake_client):
    result = run(road_trip_request(roundTrip=True, endDate="2026-11-16"), fake_client, config)
    assert all(s.days >= 1 for s in result.stops[1:])
    stayed = {d.stop_index for d in result.days if d.kind == "explore"}
    assert {1, 2} <= stayed


def test_a_round_trip_listing_home_as_the_last_stop_is_the_same_trip(config, fake_client):
    from recommendation_system.tests.helpers import stop
    stops = [stop("Dallas"), stop("Grand Canyon National Park")]
    plain = run(road_trip_request(roundTrip=True, endDate="2026-11-16", stops=stops), fake_client, config)
    listed = run(road_trip_request(roundTrip=True, endDate="2026-11-16", stops=stops + [stops[0]]),
                 FakePlacesClient(config), config)
    assert [s.name for s in listed.stops] == [s.name for s in plain.stops]
    assert [d.kind for d in listed.days] == [d.kind for d in plain.days]


def test_trip_too_short_for_the_drive(config, fake_client):
    with pytest.raises(TripTooShort):
        run(road_trip_request(endDate="2026-11-03"), fake_client, config)


def test_unknown_stop_is_location_not_found(config, fake_client):
    with pytest.raises(LocationNotFound):
        run(make_request(stops=[{"placeId": "fake_nowhere", "name": "Nowhere"}]), fake_client, config)


def test_a_business_sharing_the_name_is_rejected(config, fake_client):
    with pytest.raises(LocationNotAnArea):
        run(make_request(stops=[{"placeId": STADIUM_ID, "name": "Barcelona"}]), fake_client, config)


def test_replanning_from_stored_pool_matches_and_skips_search(config, fake_client):
    first = run(make_request(), fake_client, config)
    pool = SearchPool(
        stops=[_stop(first.stops[0])],
        legs=[],
        candidates=[candidate_from_recommendation(r) for r in first.recommendations],
        bubbles=first.pool.bubbles,
    )
    replay_client = FakePlacesClient(config)
    second = run(make_request(), replay_client, config, pool=pool)
    assert replay_client.request_count == 0
    assert [d.model_dump() for d in second.days] == [d.model_dump() for d in first.days]


def _stop(out):
    return ResolvedStop(out.index, out.query, out.name, out.place_id, LatLng(out.location.lat, out.location.lng),
                        out.radius_km)


def test_meals_favor_the_citys_local_food(config, fake_client):
    result = run(make_request(), fake_client, config)
    meal_spots = [r for r in result.recommendations if r.category in config.meals.categories]
    picks = [r for r in meal_spots if r.local_pick]
    assert picks
    # Spanish and tapas places serve Spain's own food (sources.local_cuisines), so they're local picks...
    local = [r for r in meal_spots if r.primary_type in ("spanish_restaurant", "tapas_restaurant")]
    assert local and all(r.local_pick and r.score_breakdown["local_cuisine"] == 1.0 for r in local)
    # ...and on average they outrank the restaurants serving other food.
    foreign = [r for r in meal_spots if r.primary_type in ("italian_restaurant", "japanese_restaurant",
                                                           "american_restaurant", "mexican_restaurant")]
    assert sum(r.score for r in local) / len(local) > sum(r.score for r in foreign) / len(foreign)
    # A restaurant famous enough for Wikipedia, serving local food, is among the very best.
    quatre_gats = next(r for r in meal_spots if r.name == "Els Quatre Gats")
    assert quatre_gats.rank in sorted(r.rank for r in meal_spots)[:3]
    assert "A well-known local spot" in quatre_gats.reasons
    # They're eaten when the day is near them (meals stay within schedule.meal_search_km).
    assert any(r.status == "scheduled" for r in picks)


def test_driving_days_never_double_back(config, fake_client):
    result = run(road_trip_request(), fake_client, config)
    by_id = {r.place_id: r for r in result.recommendations}
    for day in [d for d in result.days if d.kind == "transit"]:
        kms = [by_id[a.place_id].along_route_km for a in day.activities
               if a.place_id and by_id[a.place_id].segment == "route"]
        assert kms == sorted(kms), f"{day.date}: {kms}"


def test_driving_days_end_in_towns_with_hotels(config, fake_client):
    result = run(road_trip_request(), fake_client, config)
    nights = [d for d in result.days if d.kind == "transit" and d.stop_index is None]
    assert nights and all(d.overnight for d in nights)  # each mid-drive night is in a named town


def test_the_starting_city_gets_one_search_the_drive_gets_its_own(config, fake_client):
    result = run(road_trip_request(), fake_client, config)
    dallas = LatLng(result.stops[0].location.lat, result.stops[0].location.lng)
    landmark_centers = [args[0] for kind, args in fake_client.calls if kind == "search_landmarks"]
    assert sum(c == dallas for c in landmark_centers) == 1  # one thing to do before leaving, at its center
    # The drive gets its own landmark searches, so roadside sights and famous diners are found the whole way.
    assert sum(1 for r in result.recommendations if r.segment == "route" and r.landmark) >= 3
    assert any(kind == "search_nearby" and args[2] == tuple(config.road_trip.lodging_types)
               for kind, args in fake_client.calls)


def test_fastest_route_is_the_default_and_scenic_compares_alternatives(config):
    fastest_client, scenic_client = FakePlacesClient(config), FakePlacesClient(config)
    fastest = run(road_trip_request(), fastest_client, config)
    scenic = run(road_trip_request(preferences={"styles": ["nature"], "routeStyle": "scenic"}), scenic_client, config)
    assert not any(kind == "compute_leg_routes" for kind, _ in fastest_client.calls)
    leg_calls = [args for kind, args in scenic_client.calls if kind == "compute_leg_routes"]
    assert (True, False) in leg_calls and (False, True) in leg_calls  # alternatives and avoid-highways, per leg
    for slow, fast in zip(scenic.legs, fastest.legs):
        assert slow.duration_min <= fast.duration_min * (1 + config.road_trip.scenic_max_extra_time) + 0.5


def test_off_path_distance_only_narrows_the_road_never_the_added_stops(config):
    """Each added stop is planned like a trip's own destination: its whole area, whatever detourKm is."""
    def segments(detour_km: float) -> dict[str, int]:
        request = road_trip_request(endDate="2026-11-16", preferences={"styles": ["nature"], "detourKm": detour_km})
        result = run(request, FakePlacesClient(config), config)
        counts: dict[str, int] = {}
        for r in result.recommendations:
            counts[r.segment] = counts.get(r.segment, 0) + 1
        return counts

    tight, wide = segments(1), segments(50)
    assert tight["route"] < wide["route"]
    assert {k: v for k, v in tight.items() if k != "route"} == {k: v for k, v in wide.items() if k != "route"}
