"""Tests for excluding locations/places from suggestions and generated itinerary."""

import asyncio
from datetime import datetime, timezone

import pytest

from recommendation_system import engine
from recommendation_system.schemas import StopInput
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request, road_trip_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, client, config):
    return asyncio.run(engine.generate(request, client, config, now=NOW))


def planned_names(result):
    return {a.name for d in result.days for a in d.activities if a.name}


def test_excluded_place_by_id_is_not_scheduled_or_suggested(config, fake_client):
    # Base run without exclusion has Sagrada Família
    base_req = make_request()
    base_res = run(base_req, fake_client, config)
    assert "Sagrada Família" in planned_names(base_res)
    assert any(r.name == "Sagrada Família" for r in base_res.recommendations)

    # Exclude Sagrada Família by placeId
    sagrada_id = poi_id("Sagrada Família")
    req = make_request(
        excludedPlaces=[{"placeId": sagrada_id, "name": "Sagrada Família"}]
    )
    result = run(req, fake_client, config)

    # It must not be in planned activities
    assert "Sagrada Família" not in planned_names(result)
    # It must not be in recommendations / suggestions
    assert not any(r.name == "Sagrada Família" or r.place_id == sagrada_id for r in result.recommendations)


def test_excluded_place_by_name_is_filtered(config, fake_client):
    # Exclude by name even if placeId is different
    req = make_request(
        excludedPlaces=[{"placeId": "custom_id_123", "name": "Park Güell"}]
    )
    result = run(req, fake_client, config)

    assert "Park Güell" not in planned_names(result)
    assert not any(r.name == "Park Güell" for r in result.recommendations)


def test_excluded_place_in_preferences_is_filtered(config, fake_client):
    # Exclude inside preferences.excluded_places
    sagrada_id = poi_id("Sagrada Família")
    req = make_request(
        preferences={
            "styles": ["museums"],
            "pace": "moderate",
            "excludedPlaces": [{"placeId": sagrada_id, "name": "Sagrada Família"}],
        }
    )
    result = run(req, fake_client, config)

    assert "Sagrada Família" not in planned_names(result)
    assert not any(r.place_id == sagrada_id for r in result.recommendations)


def test_replan_from_stored_search_pool_respects_exclusions(config, fake_client):
    base_req = make_request()
    base_res = run(base_req, fake_client, config)
    pool = base_res.pool
    assert any(c.place.name == "Sagrada Família" for c in pool.candidates)

    # Re-plan with exclusion using the existing search pool
    sagrada_id = poi_id("Sagrada Família")
    req = make_request(
        excludedPlaces=[{"placeId": sagrada_id, "name": "Sagrada Família"}]
    )
    replanned = engine.plan(req, pool, config, now=NOW)

    assert "Sagrada Família" not in planned_names(replanned)
    assert not any(r.name == "Sagrada Família" or r.place_id == sagrada_id for r in replanned.recommendations)


def test_explicitly_chosen_stop_is_not_filtered_by_exclusion(config, fake_client):
    # User has Barcelona as an excluded town in their preferences, BUT explicitly chose Barcelona as a trip stop
    req = make_request(
        excludedPlaces=[{"placeId": "osm_barcelona_city", "name": "Barcelona"}]
    )
    result = run(req, fake_client, config)
    # Activities inside Barcelona should still be scheduled because user explicitly chose Barcelona as the destination stop
    assert len(planned_names(result)) > 0
    assert any(r.name == "Sagrada Família" for r in result.recommendations)


def test_excluded_styles_filters_matching_candidates(config, fake_client):
    # Without exclusion, Park Güell is planned/recommended
    base_req = make_request(endDate="2026-11-05")
    base_res = run(base_req, fake_client, config)
    assert "Park Güell" in planned_names(base_res)

    # Exclude "nature" style
    req = make_request(
        endDate="2026-11-05",
        excludedStyles=["nature"],
    )
    res = run(req, fake_client, config)
    assert "Park Güell" not in planned_names(res)
    assert not any(r.name == "Park Güell" for r in res.recommendations)


def test_must_visit_is_scheduled_even_when_style_is_excluded(config, fake_client):
    # Exclude "nature", but add Park Güell as an explicit must_visit
    park_guell_id = poi_id("Park Güell")
    req = make_request(
        excludedStyles=["nature"],
        mustVisit=[{"placeId": park_guell_id, "name": "Park Güell"}],
    )
    res = run(req, fake_client, config)
    # Protected must-visit should still be planned
    assert "Park Güell" in planned_names(res)




def test_an_excluded_place_leaves_out_its_own_grounds_not_the_streets_around_it(config, fake_client):
    """A single place (not a city or region) covers only its own bounds: trips saved before activities had their own
    list kept them with the excluded locations, and one sight left out must not empty the blocks around it."""
    from recommendation_system import geo
    from recommendation_system.domain import LatLng
    from recommendation_system.tests.fakes.places import STADIUM_ID

    center = LatLng(41.3809, 2.1228)
    reach = 1.4  # the stadium's own grounds

    def distances(res):
        where = {c.place.id: c.place.location for c in res.pool.candidates}
        return [geo.haversine_km(center, where[r.place_id]) for r in res.recommendations]

    assert any(d <= reach for d in distances(run(make_request(), fake_client, config)))  # places to leave out

    result = run(make_request(excludedPlaces=[{"placeId": STADIUM_ID, "name": "Spotify Camp Nou"}]),
                 FakePlacesClient(config), config)
    assert all(d > reach for d in distances(result))
    assert result.days  # the rest of the city is still planned
    nearby = run(make_request(), FakePlacesClient(config), config)
    just_outside = {r.place_id for r, d in zip(nearby.recommendations, distances(nearby))
                    if reach < d <= reach + config.search.excluded_buffer_km}
    assert just_outside and just_outside <= {r.place_id for r in result.recommendations}  # no buffer around it


def test_an_excluded_activity_leaves_out_that_place_only(config, fake_client):
    from recommendation_system import geo

    base = run(make_request(), fake_client, config)
    target = next(r for r in base.recommendations if r.category not in config.meals.categories)
    where = {c.place.id: c.place.location for c in base.pool.candidates}
    neighbors = {r.place_id for r in base.recommendations if r.place_id != target.place_id
                 and r.name != target.name and geo.haversine_km(where[r.place_id], where[target.place_id]) <= 2}
    req = make_request()
    req = req.model_copy(update={"preferences": req.preferences.model_copy(update={
        "excluded_activities": [StopInput(place_id=target.place_id, name=target.name)]})})
    client = FakePlacesClient(config)
    result = run(req, client, config)
    kept = {r.place_id for r in result.recommendations}
    assert target.place_id not in kept and target.name not in {r.name for r in result.recommendations}
    assert neighbors and neighbors <= kept  # nothing around it goes with it
    assert ("place_area", target.place_id) not in client.calls  # never looked up as an area


def test_a_road_trips_starting_city_only_has_breakfast(config, fake_client):
    result = run(road_trip_request(), fake_client, config)
    assert any(c.segment == "start" for c in result.pool.candidates)  # searched, but not planned
    start_ids = {c.place.id for c in result.pool.candidates if c.segment == "start"}
    first = result.days[0].activities
    assert first[0].is_meal and first[0].name  # breakfast comes from the starting city
    assert not any(a.place_id in start_ids and not a.is_meal for d in result.days for a in d.activities)
