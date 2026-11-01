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


def test_multi_destination_plan_scheduling():
    config = get_recommender_config()
    start_date = date(2026, 6, 1)
    end_date = date(2026, 6, 7)  # 7 days

    req = GenerateRequest(
        trip_type="destination",
        start_date=start_date,
        end_date=end_date,
        round_trip=False,
        stops=[
            StopInput(place_id="stop_nice", name="Nice"),
            StopInput(place_id="stop_paris", name="Paris"),
        ],
        preferences=TripPreferences(styles=["sightseeing", "food"]),
    )

    stop_nice = ResolvedStop(
        index=0, query="Nice", name="Nice", place_id="stop_nice",
        location=LatLng(43.7102, 7.2620), radius_km=10.0, bubble_count=1, country_code="FR"
    )
    stop_paris = ResolvedStop(
        index=1, query="Paris", name="Paris", place_id="stop_paris",
        location=LatLng(48.8566, 2.3522), radius_km=10.0, bubble_count=1, country_code="FR"
    )

    c_nice = Candidate(
        place=Place(id="p_nice_1", name="Promenade des Anglais", location=LatLng(43.695, 7.25), types=["promenade", "attraction"], primary_type="attraction"),
        category="sightseeing",
        segment="stop:0",
        stop_index=0,
        distance_from_center_km=1.0,
        area_radius_km=10.0,
    )
    c_paris = Candidate(
        place=Place(id="p_paris_1", name="Eiffel Tower", location=LatLng(48.8584, 2.2945), types=["monument", "attraction"], primary_type="attraction"),
        category="sightseeing",
        segment="stop:1",
        stop_index=1,
        distance_from_center_km=1.0,
        area_radius_km=10.0,
    )

    pool = SearchPool(
        stops=[stop_nice, stop_paris],
        legs=[RouteLeg(distance_km=685.0, duration_min=90.0)],
        candidates=[c_nice, c_paris],
        bubbles=[],
    )

    result = plan(req, pool, config)
    assert len(result.days) == 7
    # Verify days are split between Nice and Paris
    nice_days = [d for d in result.days if d.stop_name == "Nice"]
    paris_days = [d for d in result.days if d.stop_name == "Paris"]
    assert len(nice_days) >= 1, "Nice (additional stop) must have time for activities"
    assert len(paris_days) > len(nice_days), "Paris (final destination) must have the most amount of days"
    assert len(nice_days) + len(paris_days) == 7
    assert len(result.legs) == 1
    assert result.legs[0].from_stop == 0 and result.legs[0].to_stop == 1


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


def test_round_trip_loop_with_multiple_user_stops():
    from recommendation_system.search.road_trip import build_round_trip_loop_order
    from recommendation_system import geo
    
    # 4 stops: Dallas (0), Amarillo (1), Albuquerque (2), Durango (3)
    stops = [
        ResolvedStop(index=0, query="Dallas", name="Dallas", location=LatLng(32.7767, -96.7970), radius_km=15.0, place_id="s0"),
        ResolvedStop(index=1, query="Amarillo", name="Amarillo", location=LatLng(35.2220, -101.8313), radius_km=15.0, place_id="s1"),
        ResolvedStop(index=2, query="Albuquerque", name="Albuquerque", location=LatLng(35.0844, -106.6504), radius_km=15.0, place_id="s2"),
        ResolvedStop(index=3, query="Durango", name="Durango", location=LatLng(37.2753, -107.8801), radius_km=15.0, place_id="s3"),
    ]
    
    order, spots, destination = build_round_trip_loop_order(stops)
    # Durango is the furthest point (primary destination)
    # Intermediate stops (Amarillo, Albuquerque) partitioned into outbound and return
    assert order[0] == 0 and order[-1] == 0
    assert 3 in order  # Destination visited in loop
    assert order == [0, 1, 3, 2, 0]  # Outbound via Amarillo, return via Albuquerque
    assert destination is None  # Round trip returns home
    assert set(spots) == {1, 2, 3}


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


