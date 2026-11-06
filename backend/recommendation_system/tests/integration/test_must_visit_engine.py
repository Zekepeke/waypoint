"""Must-visits through the whole pipeline: always on the plan, never outside the trip."""

import asyncio
from datetime import datetime, timezone

import pytest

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


def only_result(result):
    assert len(result.must_visit_results) == 1
    return result.must_visit_results[0]


def test_a_place_in_another_city_is_left_out_not_a_failed_plan(config, fake_client):
    """Was: MustVisitOutsideTrip failed the whole generation. Now the plan is made without it and says why."""
    result = run(make_request(mustVisit=must("Eiffel Tower")), fake_client, config)
    left_out = only_result(result)
    assert (left_out.place_id, left_out.name, left_out.status, left_out.reason) == (
        poi_id("Eiffel Tower"), "Eiffel Tower", "unscheduled", "outside_trip")
    assert left_out.reason_text and "outside" in left_out.reason_text
    assert any(w.startswith("Couldn't fit Eiffel Tower") for w in result.warnings)
    assert "Eiffel Tower" not in {a.name for a in planned(result)} and planned(result)
    assert result.pool.must_visit_skips[0].code == "outside_trip" and "Barcelona" in result.pool.must_visit_skips[0].message


def test_a_town_is_left_out_as_a_town(config, fake_client):
    """Was: MustVisitIsArea. Now it is unscheduled with reason is_area."""
    result = run(make_request(mustVisit=[{"placeId": place_id_for("Barcelona"), "name": "Barcelona"}]), fake_client, config)
    assert only_result(result).reason == "is_area" and planned(result)


def test_an_unknown_must_visit_is_left_out_by_name(config, fake_client):
    """Was: MustVisitNotFound. Now it is unscheduled with reason not_found, named."""
    result = run(make_request(mustVisit=[{"placeId": "fake_nowhere", "name": "Nowhere Café"}]), fake_client, config)
    left_out = only_result(result)
    assert (left_out.name, left_out.reason) == ("Nowhere Café", "not_found")
    assert "Nowhere Café" in result.pool.must_visit_skips[0].message


def test_some_scheduled_and_some_not_in_the_order_the_trip_lists_them(config, fake_client):
    result = run(make_request(mustVisit=[
        *must("Sagrada Família", "Eiffel Tower"),
        {"placeId": "fake_nowhere", "name": "Nowhere Café"},
        *must("Llibreria Petita"),
        {"placeId": place_id_for("Barcelona"), "name": "Barcelona"},
    ]), fake_client, config)
    assert [(r.name, r.status, r.reason) for r in result.must_visit_results] == [
        ("Sagrada Família", "scheduled", None), ("Eiffel Tower", "unscheduled", "outside_trip"),
        ("Nowhere Café", "unscheduled", "not_found"), ("Llibreria Petita", "scheduled", None),
        ("Barcelona", "unscheduled", "is_area")]
    assert all(r.reason_text for r in result.must_visit_results if r.status == "unscheduled")
    assert all(r.reason_text is None for r in result.must_visit_results if r.status == "scheduled")
    # The ones that made it keep the flag the itinerary's badge reads.
    assert {a.name for a in planned(result) if a.must_visit} == {"Sagrada Família", "Llibreria Petita"}


def test_a_place_planned_under_another_id_is_still_matched_to_the_one_picked(config, fake_client):
    """Search also finds Sagrada Família under its Wikidata id, so that is the id on the itinerary; the result is
    still under the id the member picked it by."""
    result = run(make_request(mustVisit=must("Sagrada Família")), fake_client, config)
    on_plan = next(a for a in planned(result) if a.name == "Sagrada Família")
    assert on_plan.place_id != poi_id("Sagrada Família")
    assert result.pool.must_visit_ids == {poi_id("Sagrada Família"): on_plan.place_id}
    assert only_result(result).place_id == poi_id("Sagrada Família") and only_result(result).status == "scheduled"
    assert only_result(result).planned_place_id == on_plan.place_id  # how a page ties the stop to the entry


def test_the_same_place_twice_is_one_result(config, fake_client):
    result = run(make_request(mustVisit=must("Sagrada Família", "Sagrada Família")), fake_client, config)
    assert [r.name for r in result.must_visit_results] == ["Sagrada Família"]


def test_a_places_service_failure_still_fails_the_generation(config):
    """Only not-found, town and outside-the-trip are reported per place; the places service failing is not."""
    class Down(FakePlacesClient):
        async def place_details(self, place_id):
            raise RuntimeError("places service unavailable")

    with pytest.raises(RuntimeError, match="unavailable"):
        run(make_request(mustVisit=must("Sagrada Família")), Down(config), config)


def test_closed_every_day_and_no_room_are_told_apart(config):
    from datetime import date
    from types import SimpleNamespace

    from recommendation_system.domain import LatLng, Place

    def place(pid, periods):
        return Place(id=pid, name=pid, location=LatLng(41.0, 2.0), opening_periods=periods)

    sundays_only = [{"open": {"day": 0, "hour": 9, "minute": 0}, "close": {"day": 0, "hour": 17, "minute": 0}}]
    scored = [SimpleNamespace(candidate=SimpleNamespace(must_visit=True), place=place("shut", sundays_only)),
              SimpleNamespace(candidate=SimpleNamespace(must_visit=True), place=place("busy", None))]
    request = SimpleNamespace(must_visit=[SimpleNamespace(place_id="shut", name="Shut"),
                                          SimpleNamespace(place_id="busy", name="Busy")])
    pool = SimpleNamespace(must_visit_skips=[], must_visit_ids={})
    monday_tuesday = [date(2026, 11, 2), date(2026, 11, 3)]
    results = engine._must_visit_results(request, pool, scored, [], monday_tuesday)
    assert [(r.name, r.reason) for r in results] == [("Shut", "closed_on_trip_dates"), ("Busy", "no_room")]
    # Open on a day the trip covers: that is not what kept it out.
    with_sunday = engine._must_visit_results(request, pool, scored, [], [date(2026, 11, 1), *monday_tuesday])
    assert with_sunday[0].reason == "no_room"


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


def test_road_trip_leaves_out_the_other_coast(config, fake_client):
    """Was: MustVisitOutsideTrip failed the generation. Now the drive is planned and the pier is unscheduled."""
    result = run(dallas_durango(mustVisit=must("Santa Monica Pier", "Cadillac Ranch")), fake_client, config)
    assert [(r.name, r.status, r.reason) for r in result.must_visit_results] == [
        ("Santa Monica Pier", "unscheduled", "outside_trip"), ("Cadillac Ranch", "scheduled", None)]
    assert "from your route" in result.pool.must_visit_skips[0].message
    assert "Santa Monica Pier" not in {a.name for a in planned(result)}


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


def test_a_famous_hotel_the_landmark_search_finds_is_never_a_stop(config, fake_client, monkeypatch):
    """Lodging takes no time (duration_min 0): a famous hotel among Wikipedia's landmarks (Hotel Arts) would be a
    0-minute visit that every later edit refuses (it must end after it starts), so it's never scheduled or offered."""
    from recommendation_system.tests.fakes import places as fake_places

    landmarks = [*fake_places.KNOWN_LANDMARKS["Barcelona"], ("Hotel Arts", "Q1425790", 41.3868, 2.1963, "lodging", 120)]
    monkeypatch.setitem(fake_places.KNOWN_LANDMARKS, "Barcelona", landmarks)
    result = run(make_request(), fake_client, config)

    assert "Hotel Arts" not in {a.name for a in planned(result)}
    assert all(r.status not in ("scheduled", "suggested") for r in result.recommendations if r.name == "Hotel Arts")
    assert all(a.end_time > a.start_time for a in planned(result) if a.start_time and a.end_time)
