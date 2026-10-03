from datetime import date, datetime, timezone
import pytest

from recommendation_system.schemas.common import LatLngOut
from recommendation_system.schemas.itinerary import Activity, Day, LegOut, StopOut
from recommendation_system.schemas.recommendation import Recommendation
from recommendation_system.schemas.responses import Counts, GenerateResponse
from scheduling.two_tier_plan import (
    build_two_tier_plan,
    to_frontend_macro_trip_locations,
    to_frontend_micro_trip_locations,
)


def _make_dummy_response() -> GenerateResponse:
    stops = [
        # Stop 0: Multi-activity city with overnight stay (2 days)
        StopOut(
            index=0,
            query="Chicago, IL",
            name="Chicago",
            place_id="place-chicago",
            location=LatLngOut(lat=41.8781, lng=-87.6298),
            radius_km=15.0,
            days=2,
        ),
        # Stop 1: Pass-through city with no overnight stay (days == 0)
        StopOut(
            index=1,
            query="Lafayette, IN",
            name="Lafayette",
            place_id="place-lafayette",
            location=LatLngOut(lat=40.4173, lng=-86.8753),
            radius_km=8.0,
            days=0,
        ),
        # Stop 2: Destination with single attraction (1 day)
        StopOut(
            index=2,
            query="Brown County State Park, IN",
            name="Brown County",
            place_id="place-brown-county",
            location=LatLngOut(lat=39.1628, lng=-86.2239),
            radius_km=10.0,
            days=1,
        ),
    ]

    days = [
        # Day 0 in Chicago (explore)
        Day(
            date=date(2026, 10, 5),
            day_index=0,
            kind="explore",
            stop_index=0,
            stop_name="Chicago",
            pillar_name="Art Institute",
            pillar_place_id="place-art-institute",
            activities=[
                Activity(
                    name="Art Institute of Chicago",
                    place_id="place-art-institute",
                    category="museum",
                    start_time="09:00",
                    end_time="11:30",
                    location=LatLngOut(lat=41.8796, lng=-87.6237),
                ),
                Activity(
                    name="Millennium Park",
                    place_id="place-millennium-park",
                    category="park",
                    start_time="12:00",
                    end_time="13:30",
                    location=LatLngOut(lat=41.8826, lng=-87.6226),
                ),
            ],
        ),
        # Day 1 in Chicago (explore)
        Day(
            date=date(2026, 10, 6),
            day_index=1,
            kind="explore",
            stop_index=0,
            stop_name="Chicago",
            pillar_name="Field Museum",
            pillar_place_id="place-field-museum",
            activities=[
                Activity(
                    name="Field Museum",
                    place_id="place-field-museum",
                    category="museum",
                    start_time="10:00",
                    end_time="12:30",
                    location=LatLngOut(lat=41.8663, lng=-87.6170),
                ),
            ],
        ),
        # Day 2: Transit day driving through Lafayette with pass-through stop and highway detour
        Day(
            date=date(2026, 10, 7),
            day_index=2,
            kind="transit",
            stop_index=None,
            stop_name="On the road",
            activities=[
                # Pass-through stop at Lafayette
                Activity(
                    name="Purdue Bell Tower, Lafayette",
                    place_id="place-purdue-tower",
                    category="landmark",
                    start_time="11:00",
                    end_time="11:45",
                    location=LatLngOut(lat=40.4275, lng=-86.9170),
                    reasons=["Pass-through stop at Lafayette"],
                ),
                # Roadside scenic highway detour
                Activity(
                    name="Scenic Covered Bridge",
                    place_id="place-bridge-detour",
                    category="viewpoint",
                    start_time="14:00",
                    end_time="14:30",
                    location=LatLngOut(lat=39.8000, lng=-86.5000),
                    reasons=["4 km off your route"],
                ),
            ],
        ),
        # Day 3 at Brown County (explore, single attraction)
        Day(
            date=date(2026, 10, 8),
            day_index=3,
            kind="explore",
            stop_index=2,
            stop_name="Brown County",
            activities=[
                Activity(
                    name="Hesitation Point Lookout",
                    place_id="place-hesitation-pt",
                    category="viewpoint",
                    start_time="10:00",
                    end_time="12:00",
                    location=LatLngOut(lat=39.1650, lng=-86.2300),
                ),
            ],
        ),
    ]

    legs = [
        LegOut(index=0, from_stop=0, to_stop=1, distance_km=200.0, duration_min=120.0, transit_days=1),
        LegOut(index=1, from_stop=1, to_stop=2, distance_km=150.0, duration_min=90.0, transit_days=0),
    ]

    suggestions = [
        Recommendation(
            place_id="sug-1",
            name="Navy Pier",
            location=LatLngOut(lat=41.8917, lng=-87.6043),
            category="entertainment",
            score=4.5,
            score_breakdown={},
            reasons=["Iconic pier"],
            status="suggested",
            rank=1,
            segment="Chicago",
            stop_index=0,
            fetched_at=datetime.now(timezone.utc),
        ),
    ]

    return GenerateResponse(
        trip_id="test-trip-123",
        generated_at=datetime.now(timezone.utc),
        config_version="2026-10-02.1",
        reused_search_pool=False,
        places_requests=5,
        stops=stops,
        legs=legs,
        days=days,
        counts=Counts(total=10, scheduled=5, suggested=1, below_threshold=4),
        suggestions=suggestions,
    )


def test_build_two_tier_plan_multi_activity_overnight_city():
    gen_resp = _make_dummy_response()
    tiered = build_two_tier_plan(gen_resp)

    # Chicago has 3 activities across 2 days, overnight stay -> city itself is Tier 1 macro location
    chicago = tiered.tier1_main_stops[0]
    assert chicago.name == "Chicago"
    assert chicago.stop_type == "city_destination"
    assert chicago.is_overnight is True
    assert chicago.is_promoted_from_activity is False
    assert chicago.routing_target_name == "Chicago"
    assert chicago.routing_target_place_id == "place-chicago"
    assert chicago.location.lat == 41.8781

    # Tier 2 holds the 3 individual activities
    assert len(chicago.activities) == 3
    assert chicago.activities[0].name == "Art Institute of Chicago"
    assert chicago.activities[0].is_main_routing_location is False
    assert len(chicago.suggestions) == 1
    assert chicago.suggestions[0].name == "Navy Pier"


def test_build_two_tier_plan_pass_through_city():
    gen_resp = _make_dummy_response()
    tiered = build_two_tier_plan(gen_resp)

    # Lafayette has days == 0 -> promoted pass-through activity used for main routing
    lafayette = tiered.tier1_main_stops[1]
    assert lafayette.name == "Lafayette"
    assert lafayette.stop_type == "pass_through_stop"
    assert lafayette.is_overnight is False
    assert lafayette.is_promoted_from_activity is True
    assert lafayette.routing_target_name == "Purdue Bell Tower, Lafayette"
    assert lafayette.routing_target_place_id == "place-purdue-tower"
    assert lafayette.location.lat == 40.4275


def test_build_two_tier_plan_single_activity_location():
    gen_resp = _make_dummy_response()
    tiered = build_two_tier_plan(gen_resp)

    # Brown County has only 1 activity -> promoted single location
    brown_county = tiered.tier1_main_stops[2]
    assert brown_county.name == "Brown County"
    assert brown_county.stop_type == "single_location"
    assert brown_county.is_promoted_from_activity is True
    assert brown_county.routing_target_name == "Hesitation Point Lookout"
    assert brown_county.routing_target_place_id == "place-hesitation-pt"
    assert brown_county.location.lat == 39.1650
    assert brown_county.activities[0].is_main_routing_location is True


def test_build_two_tier_plan_route_waypoints_and_detour():
    gen_resp = _make_dummy_response()
    tiered = build_two_tier_plan(gen_resp)

    # Waypoints sequence for Tier 1 highway route:
    # 1. Chicago (origin)
    # 2. Purdue Bell Tower (pass_through)
    # 3. Hesitation Point Lookout (destination)
    # Plus intermediate highway detour: Scenic Covered Bridge
    wp_names = [wp.name for wp in tiered.tier1_route_waypoints]
    assert "Chicago" in wp_names
    assert "Purdue Bell Tower, Lafayette" in wp_names
    assert "Scenic Covered Bridge" in wp_names
    assert "Hesitation Point Lookout" in wp_names

    # Check waypoint roles
    roles = {wp.name: wp.waypoint_role for wp in tiered.tier1_route_waypoints}
    assert roles["Chicago"] == "origin"
    assert roles["Purdue Bell Tower, Lafayette"] == "pass_through"
    assert roles["Scenic Covered Bridge"] == "highway_detour"
    assert roles["Hesitation Point Lookout"] == "destination"


def test_frontend_adapter_helpers():
    gen_resp = _make_dummy_response()
    tiered = build_two_tier_plan(gen_resp)

    # Macro locations format for frontend overview
    macro_locs = to_frontend_macro_trip_locations(tiered)
    assert len(macro_locs) == 3
    assert macro_locs[0]["name"] == "Chicago"
    assert macro_locs[0]["latitude"] == 41.8781
    assert macro_locs[0]["geometry"]["location"]["lat"] == 41.8781
    assert macro_locs[0]["nights"] == 2
    assert len(macro_locs[0]["suggestions"]) == 1

    # Micro locations format for city drilldown
    chicago_micro = to_frontend_micro_trip_locations(tiered.tier1_main_stops[0])
    assert len(chicago_micro) == 3
    assert chicago_micro[0]["name"] == "Art Institute of Chicago"
    assert chicago_micro[0]["latitude"] == 41.8796
    assert chicago_micro[0]["geometry"]["location"]["lat"] == 41.8796
