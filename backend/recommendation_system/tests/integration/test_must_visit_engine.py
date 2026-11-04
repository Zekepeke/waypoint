"""Must-visits through the whole pipeline: always on the plan, never outside the trip."""

import asyncio
from datetime import datetime, timezone

import pytest

from app.errors import MustVisitIsArea, MustVisitNotFound, MustVisitOutsideTrip
from recommendation_system import engine
from recommendation_system.schemas.conversion import candidate_from_recommendation
from recommendation_system.search import search_fingerprint
from recommendation_system.tests.fakes.places import FakePlacesClient, place_id_for, poi_id
from recommendation_system.tests.helpers import make_request, stop

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def must(*names: str) -> list[dict[str, str]]:
    return [{"placeId": poi_id(n), "name": n} for n in names]


def run(request, client, config):
    return asyncio.run(engine.generate(request, client, config, now=NOW))


def planned(result):
    return [a for d in result.days for a in d.activities]


def dallas_durango(**overrides):
    body = {
        "tripType": "road_trip", "startDate": "2026-11-02", "endDate": "2026-11-07",
        "stops": [stop("Dallas"), stop("Durango")], "preferences": {"styles": ["sightseeing"], "pace": "moderate"},
    }
    body.update(overrides)
    return make_request(**body)


def test_a_must_visit_nothing_would_pick_is_scheduled(config, fake_client):
    # A 3.6-star bookshop with 14 reviews matches no chosen style and scores under the threshold.
    req = make_request(mustVisit=must("Llibreria Petita"))
    result = run(req, fake_client, config)

    rec = next(r for r in result.recommendations if r.name == "Llibreria Petita")
    assert rec.must_visit and rec.status == "scheduled"
    assert rec.score < config.scoring.threshold
    assert "On your must-visit list" in rec.reasons
    activity = next(a for a in planned(result) if a.name == "Llibreria Petita")
    assert activity.must_visit and not activity.is_meal
    assert not any(a.must_visit for a in planned(result) if a.name != "Llibreria Petita")


def test_without_it_the_bookshop_is_not_planned(config, fake_client):
    result = run(make_request(), fake_client, config)
    assert "Llibreria Petita" not in {a.name for a in planned(result)}


def test_more_must_visits_than_the_pace_all_make_it(config, fake_client):
    names = ("Sagrada Família", "Park Güell", "Casa Batlló", "Llibreria Petita", "Monestir de Sant Cugat")
    req = make_request(endDate="2026-11-02", preferences={"styles": ["museums"], "pace": "relaxed"},
                       mustVisit=must(*names))
    assert len(names) > config.pace["relaxed"].activities_per_day
    result = run(req, fake_client, config)
    assert set(names) <= {a.name for a in planned(result) if a.must_visit}
    assert not [w for w in result.warnings if "Couldn't fit" in w]


def test_a_must_visit_restaurant_is_a_meal(config, fake_client):
    result = run(make_request(mustVisit=must("Quimet & Quimet")), fake_client, config)
    meal = next(a for a in planned(result) if a.name == "Quimet & Quimet")
    assert meal.is_meal and meal.must_visit


def test_a_must_visit_search_already_found_is_flagged_not_duplicated(config, fake_client):
    result = run(make_request(mustVisit=must("Sagrada Família")), fake_client, config)
    sagrada = [r for r in result.recommendations if r.name == "Sagrada Família"]
    assert len(sagrada) == 1 and sagrada[0].must_visit and sagrada[0].landmark


def test_a_must_visit_just_past_the_destination_is_planned(config, fake_client):
    result = run(make_request(mustVisit=must("Monestir de Sant Cugat")), fake_client, config)
    assert "Monestir de Sant Cugat" in {a.name for a in planned(result) if a.must_visit}
    # The search itself didn't grow: no bubble is centered past the destination's own bounds.
    assert result.stops[0].bubbles == run(make_request(), FakePlacesClient(config), config).stops[0].bubbles


def test_a_place_in_another_city_is_rejected_before_searching(config, fake_client):
    with pytest.raises(MustVisitOutsideTrip) as err:
        run(make_request(mustVisit=must("Eiffel Tower")), fake_client, config)
    assert "Eiffel Tower" in err.value.message and "Barcelona" in err.value.message
    assert not any(c[0] == "search_nearby" for c in fake_client.calls)


def test_a_town_is_not_a_must_visit(config, fake_client):
    with pytest.raises(MustVisitIsArea):
        run(make_request(mustVisit=[{"placeId": place_id_for("Barcelona"), "name": "Barcelona"}]), fake_client, config)


def test_an_unknown_must_visit_is_reported_by_name(config, fake_client):
    with pytest.raises(MustVisitNotFound) as err:
        run(make_request(mustVisit=[{"placeId": "fake_nowhere", "name": "Nowhere Café"}]), fake_client, config)
    assert "Nowhere Café" in err.value.message


def test_road_trip_must_visit_off_the_suggestion_corridor_is_a_stop_that_day(config, fake_client):
    req = dallas_durango(mustVisit=must("Cadillac Ranch"))
    result = run(req, fake_client, config)

    rec = next(r for r in result.recommendations if r.name == "Cadillac Ranch")
    assert rec.segment == "route" and rec.detour_km > config.off_path.road_trip.default_km  # past the usual corridor
    day = next(d for d in result.days if any(a.name == "Cadillac Ranch" for a in d.activities))
    assert day.kind == "transit" and day.route_from_km <= rec.along_route_km <= day.route_to_km
    assert next(a for a in day.activities if a.name == "Cadillac Ranch").must_visit


def test_road_trip_must_visit_in_the_starting_city_is_seen_before_leaving(config, fake_client):
    result = run(dallas_durango(mustVisit=must("Reunion Tower")), fake_client, config)
    assert "Reunion Tower" in {a.name for a in result.days[0].activities if a.must_visit}


def test_road_trip_rejects_the_other_coast(config, fake_client):
    with pytest.raises(MustVisitOutsideTrip) as err:
        run(dallas_durango(mustVisit=must("Santa Monica Pier")), fake_client, config)
    assert "from your route" in err.value.message


def test_scenic_route_never_drops_a_must_visit(config, fake_client):
    req = dallas_durango(mustVisit=must("Cadillac Ranch"), endDate="2026-11-07",
                         preferences={"styles": ["sightseeing"], "routeStyle": "scenic"})
    result = run(req, fake_client, config)
    assert "Cadillac Ranch" in {a.name for a in planned(result) if a.must_visit}


def test_must_visits_change_the_search_and_survive_a_stored_replan(config, fake_client):
    plain, with_must = make_request(), make_request(mustVisit=must("Llibreria Petita"))
    assert search_fingerprint(plain, config) != search_fingerprint(with_must, config)
    assert search_fingerprint(with_must, config) == search_fingerprint(
        make_request(mustVisit=must("Llibreria Petita"), endDate="2026-11-05"), config)

    result = run(with_must, fake_client, config)
    rec = next(r for r in result.recommendations if r.name == "Llibreria Petita")
    assert candidate_from_recommendation(rec).must_visit


def test_duplicate_must_visits_are_merged_and_the_list_is_capped(config):
    req = make_request(mustVisit=must("Sagrada Família") * 2)
    assert len(req.must_visit) == 1
    too_many = [{"placeId": f"fake_{i}", "name": f"Place {i}"} for i in range(config.must_visit.max_places + 1)]
    with pytest.raises(ValueError):
        make_request(mustVisit=too_many)


def test_a_scenic_route_that_would_strand_a_must_visit_falls_back_to_the_fastest(config, fake_client, monkeypatch):
    from recommendation_system.search import road_trip
    from recommendation_system.tests.fakes.places import bowed_route

    async def far_scenic(request, client, points, half_width, cfg, **_):  # a "scenic" detour 250 km off to the south
        return bowed_route(points[0], points[-1], -250, 80, cfg), []

    monkeypatch.setattr(road_trip, "choose_route", far_scenic)
    req = dallas_durango(mustVisit=must("Cadillac Ranch"), endDate="2026-11-07",
                         preferences={"styles": ["sightseeing"], "routeStyle": "scenic"})
    result = run(req, fake_client, config)
    assert any("scenic route would leave out" in w for w in result.warnings)
    assert "Cadillac Ranch" in {a.name for a in planned(result) if a.must_visit}
