import asyncio
from datetime import date, datetime, timezone

import pytest

from app.errors import LocationNotAnArea, LocationNotFound, TripTooShort
from recommendation_system import engine
from recommendation_system.domain import LatLng, ResolvedStop, SearchPool
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.tests.fakes.places import STADIUM_ID, FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request, without_en_route

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, client, config, pool=None):
    return asyncio.run(engine.generate(request, client, config, pool=pool, now=NOW))


def test_destination_trip_end_to_end(config, fake_client):
    req = make_request(preferences={"styles": ["sightseeing", "museums"], "pace": "moderate"})
    result = run(req, fake_client, config)

    assert [d.date for d in result.days] == [date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 4)]
    # the days at the destination, then the day home: nothing planned but the way home
    assert [d.kind for d in result.days] == ["explore", "explore", "departure"]
    assert result.days[-1].activities == [] and result.days[-1].stop_name.startswith("Barcelona →")
    for day in result.days[:-1]:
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
    assert len(nearby) == len(centers)  # one search per bubble, things to do and places to eat together
    landmark_searches = sum(c[0] == "search_landmarks" for c in fake_client.calls)
    assert landmark_searches >= 1
    # Landmark searches are 10 km circles (Wikipedia's geosearch limit) laid over the whole covered area.
    assert all(args[1] == config.search.landmark_radius_km for kind, args in fake_client.calls
               if kind == "search_landmarks")
    # Every bubble is searched; nothing is dropped to fit a budget.
    assert fake_client.request_count == 1 + landmark_searches + len(centers)  # + place details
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
    config = without_en_route(config)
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
    config = without_en_route(config)
    fake_client = FakePlacesClient(config)
    result = run(road_trip_request(roundTrip=True, endDate="2026-11-16"), fake_client, config)
    # Yosemite lies out past the Grand Canyon on the same road, so home goes through a city worth a trip of its own
    # (stop 3, added), not back through the Grand Canyon.
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 2), (2, 3), (3, 0)]
    assert result.stops[3].name not in ("Dallas", "Grand Canyon National Park", "Yosemite National Park")
    assert result.days[-1].kind == "transit"  # the trip ends driving home
    assert result.stops[1].days >= 1 and result.stops[2].days >= 1  # the far end is a stopping spot too


def test_every_added_location_needs_a_night(config, fake_client):
    with pytest.raises(TripTooShort):  # the drive fits in 14 days, but not with a night at each of the stops
        run(road_trip_request(roundTrip=True, endDate="2026-11-13"), fake_client, config)


def test_every_added_location_is_a_stay(config, fake_client):
    result = run(road_trip_request(roundTrip=True, endDate="2026-11-16"), fake_client, config)
    assert all(s.days >= 1 for s in result.stops[1:3])  # the traveler's own; the return anchor is a bonus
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
    config = without_en_route(config)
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


def test_every_added_stop_is_guaranteed_a_day_of_its_own_activities(config, fake_client):
    result = run(road_trip_request(endDate="2026-11-12"), fake_client, config)  # Dallas, Grand Canyon, Yosemite
    for stop in result.stops[1:]:
        days = [d for d in result.days if d.kind == "explore" and d.stop_index == stop.index]
        assert days, f"{stop.name} has no day of its own"
        assert any(not a.is_meal for a in days[0].activities)  # real activities, not just meals


def test_each_stay_gets_its_own_hotel_window_from_the_plan(config, fake_client):
    config = without_en_route(config)
    fake_client = FakePlacesClient(config)
    from datetime import timedelta

    from app.services.hotels.stays import stays_from_plan

    result = run(road_trip_request(endDate="2026-11-12"), fake_client, config)
    stays = [s for s in stays_from_plan(result.days, result.stops) if s.kind == "stop"]
    assert [s.stop_index for s in stays] == [1, 2]  # the added stop and the destination; not the start
    for stay in stays:
        mine = [d.date for d in result.days if d.kind == "explore" and d.stop_index == stay.stop_index]
        assert stay.check_out == max(mine) + timedelta(days=1)
        assert stay.check_in == min(mine) - timedelta(days=1)  # the evening the drive arrives
        assert stay.nights == len(mine) + 1 == len(stay.dates)
    assert stays[0].check_out <= stays[1].check_in  # the stays never overlap


def test_every_night_of_the_trip_has_somewhere_to_sleep(config, fake_client):
    from datetime import timedelta

    from app.services.hotels.stays import stays_from_plan

    result = run(road_trip_request(endDate="2026-11-12"), fake_client, config)
    stays = stays_from_plan(result.days, result.stops)
    nights = sorted(d for s in stays for d in s.dates)
    assert len(nights) == len(set(nights))  # no night is claimed twice
    assert any(s.kind == "road" for s in stays)  # the drive's overnights are on the list too
    first, last = result.days[0].date, result.days[-1].date
    assert nights == [first + timedelta(days=i) for i in range((last - first).days + 1)]  # the trip ends at its hotel


def _chicago_lafayette_dallas(end_date: str):
    from recommendation_system.tests.helpers import stop
    return road_trip_request(stops=[stop("Chicago"), stop("West Lafayette"), stop("Dallas")], endDate=end_date,
                             preferences={"styles": ["sightseeing"], "pace": "moderate"})


def test_a_close_stop_becomes_a_same_day_visit_when_there_are_no_days_for_a_full_one(config, fake_client):
    full = run(_chicago_lafayette_dallas("2026-11-07"), fake_client, config)  # 6 days: a full day at the stop
    assert full.stops[1].days == 1 and not any("same-day" in w for w in full.warnings)

    result = run(_chicago_lafayette_dallas("2026-11-06"), FakePlacesClient(config), config)  # 5 days
    assert result.stops[1].days == 0
    assert any("same-day visit" in w and "West Lafayette" in w for w in result.warnings)
    arrival = result.days[0]  # a short drive, then sights at the stop
    assert arrival.kind == "transit" and arrival.stop_index == 1
    # sights that are open by then (an evening arrival skips a church that closes at 6 and a park after dark)
    assert sum(not a.is_meal for a in arrival.activities) >= 1
    assert result.days[1].kind == "transit"  # moves on the next morning
    assert result.stops[2].days >= 1  # the destination still gets its day


def test_the_trip_never_loses_its_start(config, fake_client):
    for end in ("2026-11-06", "2026-11-07"):
        result = run(_chicago_lafayette_dallas(end), FakePlacesClient(config), config)
        drives = [d for d in result.days if d.kind == "transit"]
        assert drives[0].route_from_km == 0 and result.days[0].kind == "transit"
        for a, b in zip(drives, drives[1:]):  # no gaps: every km of the road is on some day
            assert b.route_from_km == pytest.approx(a.route_to_km, abs=0.2)


def test_a_far_stop_is_never_a_same_day_visit(config, fake_client):
    with pytest.raises(TripTooShort):  # Dallas is 15+ hours from West Lafayette
        run(_chicago_lafayette_dallas("2026-11-05"), fake_client, config)


def test_added_stops_do_not_replace_the_roadside_stops_on_the_drive(config):
    from recommendation_system.tests.helpers import stop

    def roadside_per_drive_hour(stops, end):
        request = road_trip_request(stops=stops, endDate=end,
                                    preferences={"styles": ["nature", "sightseeing"], "stopFrequency": "many"})
        result = run(request, FakePlacesClient(config), config)
        by_id = {r.place_id: r for r in result.recommendations}
        drives = [d for d in result.days if d.kind == "transit"]
        stops_on_road = sum(1 for d in drives for a in d.activities
                            if not a.is_meal and a.place_id and by_id[a.place_id].segment == "route")
        return stops_on_road / (sum(d.drive_minutes for d in drives) / 60)

    direct = roadside_per_drive_hour([stop("Dallas"), stop("Los Angeles")], "2026-11-13")
    via = roadside_per_drive_hour([stop("Dallas"), stop("Grand Canyon National Park"), stop("Los Angeles")],
                                  "2026-11-13")
    assert via >= 0.7 * direct  # the stop in the middle doesn't take the road's sights away


def test_the_stay_at_an_added_stop_is_at_most_two_thirds_of_the_destinations(config):
    from recommendation_system.tests.helpers import stop
    for end in ("2026-11-12", "2026-11-15"):
        request = road_trip_request(stops=[stop("Dallas"), stop("Grand Canyon National Park"), stop("Los Angeles")],
                                    endDate=end)
        result = run(request, FakePlacesClient(config), config)
        assert result.stops[1].days <= max(1, result.stops[2].days * 2 // 3)


def test_a_night_on_the_road_has_a_stay_even_when_the_plan_has_no_hotel_coordinates(config, fake_client):
    from app.services.hotels.stays import stays_from_plan

    result = run(road_trip_request(endDate="2026-11-12"), fake_client, config)
    for day in result.days:  # a plan saved before the engine kept where each night's hotels are
        day.overnight_location = None
    roads = [s for s in stays_from_plan(result.days, result.stops) if s.kind == "road"]
    nights = [d for d in result.days if d.kind == "transit" and d.overnight]
    assert len(roads) == len(nights) > 0
    assert all(s.lat is None and s.lng is None and s.name for s in roads)  # found by the town's name instead


class _NoDestinations(FakePlacesClient):
    """Nothing worth a trip of its own anywhere: the way home has to be the same road."""

    async def search_destinations(self, center, radius_km):
        self.request_count += 1
        return []


def _dallas_durango_round_trip(end_date="2026-11-16"):
    from recommendation_system.tests.helpers import stop
    return road_trip_request(stops=[stop("Dallas"), stop("Durango")], roundTrip=True, endDate=end_date,
                             preferences={"styles": ["nature", "sightseeing"], "stopFrequency": "many"})


def test_a_round_trip_home_goes_through_a_city_worth_a_trip_of_its_own(config, fake_client):
    config = without_en_route(config)
    fake_client = FakePlacesClient(config)
    result = run(_dallas_durango_round_trip(), fake_client, config)
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 2), (2, 0)]
    anchor = result.stops[2]
    assert anchor.name not in ("Dallas", "Durango") and anchor.days >= 1  # a stay of its own, planned like a stop
    destinations = [c for c in fake_client.calls if c[0] == "search_destinations"]
    assert len(destinations) == 1  # the anchor came from one wide query


def test_a_round_trip_through_a_circle_of_places_adds_nothing_and_asks_nothing(config):
    config = without_en_route(config)
    from recommendation_system.tests.helpers import stop
    client = FakePlacesClient(config)
    request = road_trip_request(stops=[stop("Dallas"), stop("Los Angeles"), stop("Chicago")], roundTrip=True,
                                endDate="2026-11-24")
    result = run(request, client, config)
    assert len(result.stops) == 3 and not any(c[0] == "search_destinations" for c in client.calls)
    assert [(l.from_stop, l.to_stop) for l in result.legs][-1][1] == 0  # and the last leg goes home


def test_when_no_city_fits_the_way_home_is_the_same_road_with_different_stops(config):
    result = run(_dallas_durango_round_trip(), _NoDestinations(config), config)
    assert len(result.stops) == 2 and any("same road" in w for w in result.warnings)
    by_id = {r.place_id: r for r in result.recommendations}
    drives = [d for d in result.days if d.kind == "transit"]
    turn = result.legs[0].distance_km
    out, back = [], []
    for d in drives:
        for a in d.activities:
            if not a.is_meal and a.place_id and by_id[a.place_id].segment == "route":
                (out if (d.route_to_km or 0) <= turn + 1 else back).append(a.place_id)
    assert out and back  # both directions have stops of their own
    assert not set(out) & set(back)  # and none repeats on the way back


def test_replanning_from_a_stored_search_keeps_the_route_order(config, fake_client):
    from recommendation_system.api.service import _metadata

    request = _dallas_durango_round_trip()
    first = run(request, fake_client, config)
    assert first.pool.order == [0, 1, 2, 0] and first.pool.spots == [1, 2]
    stored = _metadata(first, "fingerprint", config, False, ["tourist_attraction"])["routeOrder"]
    assert stored == {"order": [0, 1, 2, 0], "spots": [1, 2], "destination": None, "userStops": 2}
    again = run(request, FakePlacesClient(config), config, pool=first.pool)
    assert [(l.from_stop, l.to_stop) for l in again.legs] == [(0, 1), (1, 2), (2, 0)]


def test_a_round_trip_outside_the_united_states_comes_home_the_same_route(config):
    from recommendation_system.tests.helpers import stop
    client = FakePlacesClient(config)
    request = road_trip_request(stops=[stop("Paris"), stop("Barcelona")], roundTrip=True, endDate="2026-11-12",
                                preferences={"styles": ["nature", "sightseeing"], "stopFrequency": "many"})
    result = run(request, client, config)
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 0)] and len(result.stops) == 2
    assert not any(c[0] in ("search_destinations", "compute_leg_routes") for c in client.calls)  # no search, no other road
    assert any("no list of places worth a trip" in w for w in result.warnings)
    by_id = {r.place_id: r for r in result.recommendations}
    turn = result.legs[0].distance_km
    out, back = set(), set()
    for d in (d for d in result.days if d.kind == "transit"):
        for a in d.activities:
            if not a.is_meal and a.place_id and by_id[a.place_id].segment == "route":
                (out if (d.route_to_km or 0) <= turn + 1 else back).add(a.place_id)
    assert not out & back  # different stops on the way back


def _start_only_round_trip(end_date="2026-11-12", repeat_start=False):
    from recommendation_system.tests.helpers import stop
    stops = [stop("Dallas"), stop("Dallas")] if repeat_start else [stop("Dallas")]
    return road_trip_request(stops=stops, roundTrip=True, endDate=end_date,
                             preferences={"styles": ["nature", "sightseeing"], "stopFrequency": "many"})


@pytest.mark.parametrize("repeat_start", [False, True])  # the second is how the trip form saves it: start, start
def test_a_round_trip_with_only_its_start_gets_a_destination_and_a_different_way_home(config, repeat_start):
    client = FakePlacesClient(config)
    result = run(_start_only_round_trip(repeat_start=repeat_start), client, config)
    assert len(result.stops) >= 2 and result.stops[1].name != "Dallas"
    assert any("was chosen" in w and result.stops[1].name in w for w in result.warnings)
    assert result.stops[1].days >= 1  # the chosen destination is a stay, like one the traveler added
    assert result.legs[-1].to_stop == 0 and result.days[-1].kind == "transit"  # and the trip comes home
    if len(result.stops) == 3:  # a distinct way home through a second place worth the trip
        assert result.stops[2].name not in ("Dallas", result.stops[1].name)
        assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 2), (2, 0)]


def test_the_chosen_destination_and_route_survive_replanning_from_the_stored_search(config):
    from recommendation_system.api.service import _metadata
    request = _start_only_round_trip()
    first = run(request, FakePlacesClient(config), config)
    stored = _metadata(first, "f", config, False, ["tourist_attraction"])["routeOrder"]
    assert stored["userStops"] == 2  # the start and the destination chosen for it
    again = run(request, FakePlacesClient(config), config, pool=first.pool)
    assert [s.name for s in again.stops] == [s.name for s in first.stops]
    assert again.stops[1].days == first.stops[1].days >= 1


def test_a_round_trip_too_short_for_any_destination_says_to_add_one(config):
    from app.errors import StopsInvalid
    with pytest.raises(StopsInvalid, match="Add a destination"):
        run(_start_only_round_trip(end_date="2026-11-05"), FakePlacesClient(config), config)


def test_a_one_way_trip_still_needs_two_stops():
    with pytest.raises(Exception, match="at least two stops"):
        road_trip_request(stops=[__import__("recommendation_system.tests.helpers", fromlist=["stop"]).stop("Dallas")])


def _hub_request(end_date="2026-11-11", **kw):
    from recommendation_system.tests.helpers import stop
    return make_request(stops=[stop("Barcelona"), stop("Paris")], endDate=end_date, **kw)


def test_a_destination_trip_with_an_extra_destination_goes_hub_then_side_trip_then_back(config, fake_client):
    result = run(_hub_request(), fake_client, config)  # Barcelona is the hub, Paris the side trip; 10 days
    names = [d.stop_name for d in result.days]
    assert names[0] == "Barcelona" and "Paris" in names[1:-1]
    # the last day is the way home and nothing else: back from Paris, and the flight home from Barcelona
    assert names[-1].startswith("Paris → Barcelona →") and result.days[-1].kind == "departure"
    assert result.days[-1].activities == [] and result.days[-2].stop_name == "Paris"
    assert names.count("Barcelona") > names.count("Paris") >= 1
    assert all(d.kind == "explore" for d in result.days[:-1]) and len(result.days) == 10
    assert [(l.from_stop, l.to_stop, l.mode) for l in result.legs] == [(0, 1, "flight"), (1, 0, "flight")]
    # the extra destination really gets activities of its own, in its own area
    paris = [a for d in result.days if d.stop_name == "Paris" for a in d.activities if not a.is_meal]
    assert paris and all(a.location.lat > 45 for a in paris if a.location)  # Paris, not Barcelona
    assert result.stops[0].days == names.count("Barcelona") and result.stops[1].days == names.count("Paris")


def test_a_driven_side_trip_spends_days_on_the_road_and_says_why(config, fake_client):
    note = "No flight was found from Barcelona to Paris, so Paris is planned as a road trip from Barcelona instead."
    result = run(_hub_request(end_date="2026-11-16", additionalMode="road", additionalNote=note), fake_client, config)
    kinds = [d.kind for d in result.days]
    assert kinds.count("transit") >= 2 and kinds[0] == "explore" and kinds[-1] == "departure"
    assert all(l.mode == "road" for l in result.legs) and all(l.transit_days >= 1 for l in result.legs)
    assert note in result.warnings
    names = [d.stop_name for d in result.days]
    assert names.count("Paris") >= 1 and names[-1].startswith("Barcelona →")  # driven back the day before


def test_every_night_of_a_destination_trip_with_an_extra_has_a_stay_in_the_place_it_is_slept(config, fake_client):
    from datetime import timedelta
    from app.services.hotels.stays import stays_from_plan

    result = run(_hub_request(), fake_client, config)
    stays = stays_from_plan(result.days, result.stops, None, "destination")
    assert [s.name for s in stays] == ["Barcelona", "Paris"]
    first, last = result.days[0].date, result.days[-1].date
    nights = sorted(d for s in stays for d in s.dates)
    assert nights == [first + timedelta(days=i) for i in range((last - first).days)]  # all nights but the flight home's
    paris_days = {d.date for d in result.days if d.stop_name == "Paris"}
    assert set(stays[1].dates) == paris_days  # the side trip's nights are exactly its days


def test_budget_includes_the_side_trip(config, fake_client):
    plain = run(make_request(endDate="2026-11-11", departure={"placeId": "fake_paris", "name": "Paris"}), fake_client, config)
    with_extra = run(_hub_request(departure={"placeId": "fake_paris", "name": "Paris"}), FakePlacesClient(config), config)
    assert with_extra.budget.transport.usd > plain.budget.transport.usd


def test_a_long_road_trip_gives_its_searches_the_longer_deadline(config, monkeypatch):
    from recommendation_system.search import road_trip as road_trip_search

    deadlines: list[float] = []
    real = road_trip_search.run_searches

    async def recording(client, areas, deadline_s=None, landmark_grace_s=0.0):
        deadlines.append(deadline_s)
        return await real(client, areas, deadline_s, landmark_grace_s)

    monkeypatch.setattr(road_trip_search, "run_searches", recording)
    run(road_trip_request(), FakePlacesClient(config), config)  # Dallas to Yosemite: well over long_trip_km
    # At least the long trip's deadline, more when its searches take longer to send at the paced rate; never past
    # the cap.
    assert config.search.long_trip_deadline_s <= deadlines[-1] <= config.search.max_deadline_s

    short_enough = config.model_copy(update={"search": config.search.model_copy(update={"long_trip_km": 1e9})})
    deadlines.clear()
    run(road_trip_request(), FakePlacesClient(short_enough), short_enough)
    assert config.search.deadline_s <= deadlines[-1] <= config.search.max_deadline_s
