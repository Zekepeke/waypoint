import pytest
from datetime import date, timedelta
from unittest.mock import AsyncMock, patch

from recommendation_system.schemas import GenerateRequest, StopInput, TripPreferences
from recommendation_system.engine import allocate_destination_days, plan
from recommendation_system.domain import ResolvedStop, LatLng, Candidate, Place, SearchPool, RouteLeg
from recommendation_system.config import get_recommender_config
from app.services.duffel.flights import get_multi_destination_flight_route


def test_allocate_destination_days():
    # 7-day trip with 2 stops (1 additional, 1 final destination)
    # Additional stop should have time for activities (>= 1 day), final destination should have the most days
    alloc_7_2 = allocate_destination_days(7, 2)
    assert len(alloc_7_2) == 2
    assert alloc_7_2[0] >= 1
    assert alloc_7_2[1] > alloc_7_2[0]
    assert sum(alloc_7_2) == 7

    # 10-day trip with 3 stops (2 additional, 1 final destination)
    alloc_10_3 = allocate_destination_days(10, 3)
    assert len(alloc_10_3) == 3
    assert alloc_10_3[0] >= 1
    assert alloc_10_3[1] >= 1
    assert alloc_10_3[2] > alloc_10_3[0]
    assert alloc_10_3[2] > alloc_10_3[1]
    assert sum(alloc_10_3) == 10

    # 5-day trip with 2 stops
    alloc_5_2 = allocate_destination_days(5, 2)
    assert len(alloc_5_2) == 2
    assert alloc_5_2[0] >= 1
    assert alloc_5_2[1] > alloc_5_2[0]
    assert sum(alloc_5_2) == 5


def _nice_paris_pool():
    stop_paris = ResolvedStop(
        index=0, query="Paris", name="Paris", place_id="stop_paris",
        location=LatLng(48.8566, 2.3522), radius_km=10.0, bubble_count=1, country_code="FR"
    )
    stop_nice = ResolvedStop(
        index=1, query="Nice", name="Nice", place_id="stop_nice",
        location=LatLng(43.7102, 7.2620), radius_km=10.0, bubble_count=1, country_code="FR"
    )
    def candidate(i, name, segment, stop_index, lat, lng):
        return Candidate(
            place=Place(id=f"p_{i}", name=name, location=LatLng(lat, lng), types=["attraction"], primary_type="attraction"),
            category="sightseeing", segment=segment, stop_index=stop_index, distance_from_center_km=1.0, area_radius_km=10.0)
    candidates = [candidate(f"paris{i}", f"Paris sight {i}", "stop:0", 0, 48.85 + i * 0.002, 2.35) for i in range(12)]
    candidates += [candidate(f"nice{i}", f"Nice sight {i}", "stop:1", 1, 43.70 + i * 0.002, 7.26) for i in range(12)]
    legs = [RouteLeg(distance_km=685.0, duration_min=50.0), RouteLeg(distance_km=685.0, duration_min=50.0)]
    return SearchPool(stops=[stop_paris, stop_nice], legs=legs, candidates=candidates, bubbles=[])


def test_multi_destination_plan_scheduling():
    config = get_recommender_config()
    req = GenerateRequest(
        trip_type="destination", start_date=date(2026, 6, 1), end_date=date(2026, 6, 7), round_trip=False,
        stops=[StopInput(place_id="stop_paris", name="Paris"), StopInput(place_id="stop_nice", name="Nice")],
        preferences=TripPreferences(styles=["sightseeing", "food"]),
    )
    result = plan(req, _nice_paris_pool(), config)
    assert len(result.days) == 7
    names = [d.stop_name for d in result.days]
    nice_days, paris_days = names.count("Nice"), names.count("Paris")
    assert nice_days >= 1, "the extra destination must have a day of activities"
    assert paris_days > nice_days, "the main destination has the most days"
    assert nice_days + paris_days == 6
    # Paris first, a side trip to Nice, and a last day that is only the way home: back to Paris, then home
    assert names[0] == "Paris" and "Nice" in names[1:-1]
    assert result.days[-1].kind == "departure" and names[-1] == "Nice → Paris → home"
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 0)]
    assert result.stops[0].days == paris_days and result.stops[1].days == nice_days


@pytest.mark.anyio
async def test_get_multi_destination_flight_route():
    # Test multi-city flight generation with intermediate flights between locations
    flight = await get_multi_destination_flight_route(
        departure_city="New York",
        destination_cities=["Nice", "Paris"],
        departure_date="2026-07-01",
        return_date="2026-07-10",
        preferred_airline="Delta Air Lines",
    )

    assert flight is not None
    assert len(flight.segments) >= 3, "Expected at least 3 segments: NYC->Nice, Nice->Paris, Paris->NYC"
    assert flight.origin_airport is not None
    assert flight.destination_airport is not None
    assert len(flight.waypoints) >= 4, "Expected waypoints connecting all airport locations in sequence"
    assert flight.price_usd is not None and flight.price_usd > 0


@pytest.mark.anyio
async def test_round_trip_anchor_location_generated_for_2_stops():
    from recommendation_system.tests.fakes.places import FakePlacesClient
    from recommendation_system.search.road_trip import road_trip_pool
    from recommendation_system.engine import plan
    
    config = get_recommender_config()
    client = FakePlacesClient()
    
    req = GenerateRequest(
        trip_type="road_trip",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 12),
        round_trip=True,
        stops=[
            StopInput(place_id="fake_dallas", name="Dallas"),
            StopInput(place_id="fake_durango", name="Durango"),
        ],
        preferences=TripPreferences(styles=["sightseeing", "nature"]),
    )
    
    pool = await road_trip_pool(req, client, config)
    # 2 stops in request + 1 anchor location found for return trip = 3 stops in pool
    assert len(pool.stops) == 3
    assert pool.stops[0].name == "Dallas"
    assert pool.stops[1].name == "Durango"
    assert pool.stops[2].name != "Dallas" and pool.stops[2].name != "Durango"  # Distinct anchor stop
    
    # Run plan to verify scheduling at the anchor location
    result = plan(req, pool, config)
    assert len(result.days) == 12
    # Verify legs form round trip: Dallas -> Durango -> Anchor -> Dallas
    assert [(l.from_stop, l.to_stop) for l in result.legs] == [(0, 1), (1, 2), (2, 0)]
    # Verify candidates/activities exist for anchor stop
    anchor_segments = {a.segment for d in result.days for a in d.activities if hasattr(a, "segment")}
    stop_indices = {d.stop_index for d in result.days if d.stop_index is not None}
    assert 2 in stop_indices or "stop:2" in anchor_segments or any("anchor" in (a.name.lower()) for d in result.days for a in d.activities)


@pytest.mark.anyio
async def test_round_trip_with_stops_in_a_line_gets_a_distinct_way_home():
    from recommendation_system.search.round_trip import plan_round_trip
    from recommendation_system.tests.fakes.places import FakePlacesClient

    config = get_recommender_config()
    stops = [
        ResolvedStop(index=0, query="Dallas", name="Dallas", location=LatLng(32.7767, -96.7970), radius_km=15.0, place_id="s0"),
        ResolvedStop(index=1, query="Amarillo", name="Amarillo", location=LatLng(35.2220, -101.8313), radius_km=15.0, place_id="s1"),
        ResolvedStop(index=2, query="Albuquerque", name="Albuquerque", location=LatLng(35.0844, -106.6504), radius_km=15.0, place_id="s2"),
        ResolvedStop(index=3, query="Durango", name="Durango", location=LatLng(37.2753, -107.8801), radius_km=15.0, place_id="s3"),
    ]
    plan = await plan_round_trip(stops, FakePlacesClient(config), config)
    # Dallas, Amarillo, Albuquerque and Durango lie along one road: not a circle, so home is through another city
    assert plan.mode == "anchor"
    assert plan.order[:4] == [0, 1, 2, 3] and plan.order[-1] == 0 and plan.order[4] == 4  # the anchor comes last
    assert plan.stops[4].name not in {s.name for s in stops}
    assert set(plan.spots) == {1, 2, 3, 4}


@pytest.mark.anyio
async def test_round_trip_timing_warning():
    from recommendation_system.tests.fakes.places import FakePlacesClient
    from recommendation_system.search.road_trip import road_trip_pool
    from recommendation_system.engine import plan
    
    config = get_recommender_config()
    client = FakePlacesClient()
    
    # 8 days for Dallas -> Durango round trip (~2900 km, ~33h driving): tight schedule with ~4.1h driving/day
    req = GenerateRequest(
        trip_type="road_trip",
        start_date=date(2026, 6, 1),
        end_date=date(2026, 6, 8),  # 8 days
        round_trip=True,
        stops=[
            StopInput(place_id="fake_dallas", name="Dallas"),
            StopInput(place_id="fake_durango", name="Durango"),
        ],
        preferences=TripPreferences(styles=["nature"]),
    )
    
    pool = await road_trip_pool(req, client, config)
    result = plan(req, pool, config)
    # Verify timing warning is present in result.warnings
    assert any("Round-trip timing notice" in w or "limited" in w.lower() for w in result.warnings)




def test_a_round_trips_route_is_driven_back_to_the_start():
    from app.services.trips import drive_order

    # a return stop was added: start, destination, return stop, home
    assert drive_order({"routeOrder": {"order": [0, 1, 2, 0]}}, 3, True) == [0, 1, 2, 0]
    # a loop through the places: the order it drives, not the order they were listed in
    assert drive_order({"routeOrder": {"order": [0, 2, 1, 3, 0]}}, 4, True) == [0, 2, 1, 3, 0]
    # a plan saved before the order was stored: a round trip still comes home
    assert drive_order({}, 3, True) == [0, 1, 2, 0]
    assert drive_order({"routeOrder": None}, 2, True) == [0, 1, 0]
    # a one-way trip ends where it ends
    assert drive_order({}, 3, False) == [0, 1, 2]
    # a stored order that doesn't fit the stops is ignored rather than trusted
    assert drive_order({"routeOrder": {"order": [0, 7, 0]}}, 3, True) == [0, 1, 2, 0]


def test_a_driven_side_trip_has_travel_days_and_says_why():
    config = get_recommender_config()
    pool = _nice_paris_pool()
    pool.legs = [RouteLeg(distance_km=950.0, duration_min=600.0), RouteLeg(distance_km=950.0, duration_min=600.0)]
    req = GenerateRequest(
        trip_type="destination", start_date=date(2026, 6, 1), end_date=date(2026, 6, 10), round_trip=False,
        stops=[StopInput(place_id="stop_paris", name="Paris"), StopInput(place_id="stop_nice", name="Nice")],
        preferences=TripPreferences(styles=["sightseeing"], max_drive_hours_per_day=6),
        additional_mode="road", additional_note="No flights were found to Nice, so it is planned as a road trip.",
    )
    result = plan(req, pool, config)
    assert len(result.days) == 10
    kinds = [d.kind for d in result.days]
    assert kinds.count("transit") == 4  # 10 h at 6 h a day is two days each way
    assert all(l.mode == "road" and l.transit_days == 2 for l in result.legs)
    assert any("No flights were found to Nice" in w for w in result.warnings)
    # driven back to Paris over the days before, then the day home from Paris
    assert result.days[-2].kind == "transit"
    assert result.days[-1].stop_name == "Paris → home" and result.days[-1].kind == "departure"


def test_flown_side_trips_use_no_travel_days_and_say_nothing():
    config = get_recommender_config()
    req = GenerateRequest(
        trip_type="destination", start_date=date(2026, 6, 1), end_date=date(2026, 6, 7), round_trip=False,
        stops=[StopInput(place_id="stop_paris", name="Paris"), StopInput(place_id="stop_nice", name="Nice")],
        preferences=TripPreferences(styles=["sightseeing"]),
    )
    result = plan(req, _nice_paris_pool(), config)
    assert all(d.kind == "explore" for d in result.days[:-1]) and result.days[-1].kind == "departure"
    assert all(l.mode == "flight" for l in result.legs)
