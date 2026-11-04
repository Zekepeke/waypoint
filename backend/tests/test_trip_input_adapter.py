import json
import pytest
from pathlib import Path

from recommendation_system.schemas import GenerateRequest, StopInput
from scheduling.trip_input_adapter import (
    STYLE_UI_TO_ENGINE,
    convert_detour_to_km,
    export_trip_to_recommender_json,
    extract_stops_as_dict_array,
    extract_stops_from_trip_json,
    map_style_to_engine,
    map_styles_list,
    trip_json_to_generate_request,
)


def test_map_style_to_engine():
    assert map_style_to_engine("Sightseeing") == "sightseeing"
    assert map_style_to_engine("Culture & Museums") == "museums"
    assert map_style_to_engine("Food & Dining") == "food"
    assert map_style_to_engine("Nature & Outdoors") == "nature"
    assert map_style_to_engine("Beaches & Coast") == "beaches"
    assert map_style_to_engine("Relaxation & Wellness") == "relaxation"
    assert map_style_to_engine("Nightlife & Social") == "nightlife"
    assert map_style_to_engine("Adventure & Sports") == "adventure"
    assert map_style_to_engine("Shopping & Markets") == "shopping"
    assert map_style_to_engine("Roadside Attractions") == "roadside"
    assert map_style_to_engine("") is None


def test_map_styles_list():
    raw = ["Food & Dining", "Sightseeing", "Food", "InvalidUnknown"]
    mapped = map_styles_list(raw)
    assert mapped == ["food", "sightseeing"]


def test_convert_detour_to_km():
    # Directly in km
    assert convert_detour_to_km(detour_km=15.0) == 15.0
    assert convert_detour_to_km(detour_km=55.0) == 50.0
    assert convert_detour_to_km(detour_km=0.2) == 1.0

    # From miles
    assert convert_detour_to_km(max_off_path_miles=15.0) == 24.1
    assert convert_detour_to_km(max_off_path_miles=1.0) == 1.6
    # Destination trips: how far past the destination's bounds, 0 - 30 km.
    assert convert_detour_to_km(detour_km=0, trip_type="destination") == 0.0
    assert convert_detour_to_km(detour_km=100, trip_type="destination") == 30.0
    assert convert_detour_to_km(trip_type="destination") is None

    # None
    assert convert_detour_to_km() is None


def test_extract_stops_destination_trip():
    trip_json = {
        "tripType": "destination",
        "primaryDestination": "Barcelona, Spain",
        "primaryDestinationPlaceId": "ChIJ5TCOcRaYpBIRaZqO9x4EqPo",
        "additionalStops": ["Madrid, Spain"],
        "additionalStopPlaceIds": ["ChIJgTWaJvCdEmsRJmP64NYvdYw"],
    }
    stops = extract_stops_from_trip_json(trip_json)
    # The main destination first (it is the hub), then the additional destinations in the order given.
    assert [(s.place_id, s.name) for s in stops] == [
        ("ChIJ5TCOcRaYpBIRaZqO9x4EqPo", "Barcelona"),
        ("ChIJgTWaJvCdEmsRJmP64NYvdYw", "Madrid"),
    ]

    dict_stops = extract_stops_as_dict_array(trip_json)
    assert dict_stops == [
        {"placeId": "ChIJ5TCOcRaYpBIRaZqO9x4EqPo", "name": "Barcelona"},
        {"placeId": "ChIJgTWaJvCdEmsRJmP64NYvdYw", "name": "Madrid"},
    ]


def test_a_destination_trips_extras_follow_its_main_destination_even_when_stops_are_given():
    # The trip form saves only the main destination in `stops`; the extras come with it as separate fields.
    trip_json = {
        "tripType": "destination",
        "stops": [{"placeId": "bcn", "name": "Barcelona"}],
        "additionalStops": ["Madrid, Spain", "Seville, Spain", "Barcelona"],
        "additionalStopPlaceIds": ["mad", "sev", "bcn"],
    }
    assert [(s.place_id, s.name) for s in extract_stops_from_trip_json(trip_json)] == [
        ("bcn", "Barcelona"), ("mad", "Madrid"), ("sev", "Seville")]  # not Barcelona twice
    already_listed = {**trip_json, "stops": [{"placeId": "bcn", "name": "Barcelona"}, {"placeId": "sev", "name": "Seville"}]}
    assert [s.place_id for s in extract_stops_from_trip_json(already_listed)] == ["bcn", "sev"]  # given in full: used as given


def test_extract_stops_road_trip_one_way():
    trip_json = {
        "tripType": "road_trip",
        "roundTrip": False,
        "startingCity": "Chicago, IL, USA",
        "startingCityPlaceId": "start_chicago",
        "stopsAlongWay": ["St. Louis, MO, USA", "Memphis, TN, USA"],
        "stopsAlongWayPlaceIds": ["mid_stl", "mid_mem"],
        "endingCity": "New Orleans, LA, USA",
        "endingCityPlaceId": "end_nola",
    }
    stops = extract_stops_from_trip_json(trip_json)
    assert len(stops) == 4
    assert [s.place_id for s in stops] == ["start_chicago", "mid_stl", "mid_mem", "end_nola"]
    assert [s.name for s in stops] == ["Chicago", "St. Louis", "Memphis", "New Orleans"]


def test_extract_stops_road_trip_round_trip():
    trip_json = {
        "tripType": "road_trip",
        "isRoundTrip": True,
        "startingCity": "Seattle, WA, USA",
        "startingCityPlaceId": "start_seattle",
        "stopsAlongWay": ["Portland, OR, USA"],
        "stopsAlongWayPlaceIds": ["mid_portland"],
    }
    stops = extract_stops_from_trip_json(trip_json)
    assert len(stops) == 3
    assert stops[0].place_id == "start_seattle"
    assert stops[1].place_id == "mid_portland"
    assert stops[2].place_id == "start_seattle"
    assert stops[2].name == "Seattle"


def test_extract_stops_preformatted_array():
    trip_json = {
        "tripType": "road_trip",
        "stops": [
            {"placeId": "p1", "name": "City 1"},
            {"placeId": "p2", "name": "City 2"},
        ],
    }
    stops = extract_stops_from_trip_json(trip_json)
    assert len(stops) == 2
    assert stops[0].place_id == "p1"
    assert stops[1].place_id == "p2"


def test_trip_json_to_generate_request_destination():
    trip_data = {
        "name": "Summer in Tokyo",
        "tripType": "destination",
        "startDate": "2026-06-01",
        "endDate": "2026-06-07",
        "primaryDestination": "Tokyo, Japan",
        "primaryDestinationPlaceId": "tokyo_place_id",
        "preferences": {
            "styles": ["Culture & Museums", "Food & Dining"],
            "pace": "moderate",
        },
    }
    req = trip_json_to_generate_request(trip_data)
    assert isinstance(req, GenerateRequest)
    assert req.trip_type == "destination"
    assert str(req.start_date) == "2026-06-01"
    assert str(req.end_date) == "2026-06-07"
    assert len(req.stops) == 1
    assert req.stops[0].place_id == "tokyo_place_id"
    assert req.stops[0].name == "Tokyo"
    assert req.preferences.styles == ["museums", "food"]
    assert req.preferences.detour_km is None


def test_trip_json_to_generate_request_road_trip():
    trip_data = {
        "name": "Pacific Coast Highway",
        "tripType": "road_trip",
        "startDate": "2026-07-01",
        "endDate": "2026-07-06",
        "roundTrip": False,
        "startingCity": "San Francisco, CA",
        "startingCityPlaceId": "sf_id",
        "stopsAlongWay": ["Big Sur, CA", "Santa Barbara, CA"],
        "stopsAlongWayPlaceIds": ["big_sur_id", "sb_id"],
        "endingCity": "Los Angeles, CA",
        "endingCityPlaceId": "la_id",
        "preferences": {
            "styles": ["nature", "beaches"],
            "detourKm": 20.0,
            "pace": "relaxed",
            "routeStyle": "scenic",
        },
    }
    req = trip_json_to_generate_request(trip_data)
    assert isinstance(req, GenerateRequest)
    assert req.trip_type == "road_trip"
    assert req.round_trip is False
    assert str(req.start_date) == "2026-07-01"
    assert str(req.end_date) == "2026-07-06"
    assert len(req.stops) == 4
    assert req.preferences.styles == ["nature", "beaches"]
    assert req.preferences.detour_km == 20.0
    assert req.preferences.pace == "relaxed"
    assert req.preferences.route_style == "scenic"


def test_export_trip_to_recommender_json(tmp_path: Path):
    trip_data = {
        "tripType": "destination",
        "startDate": "2026-08-01",
        "endDate": "2026-08-05",
        "primaryDestination": "Paris, France",
        "primaryDestinationPlaceId": "paris_id",
        "style": "Sightseeing",
    }
    out_file = tmp_path / "recommender_request.json"
    result = export_trip_to_recommender_json(trip_data, output_path=out_file)

    assert out_file.exists()
    assert result["tripType"] == "destination"
    assert result["stops"][0]["placeId"] == "paris_id"
    assert "sightseeing" in result["preferences"]["styles"]

    with open(out_file, "r", encoding="utf-8") as f:
        loaded = json.load(f)
    assert loaded == result


def test_must_visit_passes_through_to_the_generate_request():
    trip = {
        "tripType": "destination",
        "startDate": "2026-11-02",
        "endDate": "2026-11-03",
        "primaryDestination": "Barcelona, Spain",
        "primaryDestinationPlaceId": "osm_R347950",
        "mustVisit": [
            {"placeId": "osm_W23762981", "name": "Sagrada Família", "address": "Barcelona",
             "location": {"lat": 41.4, "lng": 2.17}, "addedBy": "uid-1"},
            {"placeId": "", "name": "no id"},  # malformed: skipped
            "not an object",
        ],
    }
    req = trip_json_to_generate_request(trip)
    assert [(m.place_id, m.name) for m in req.must_visit] == [("osm_W23762981", "Sagrada Família")]
    assert trip_json_to_generate_request({**trip, "mustVisit": None}).must_visit == []
