"""Budgets through the whole pipeline: every visit priced, the trip added up, and the plan fitted to the budget."""

import asyncio
from datetime import datetime, timezone

import pytest

from app.schemas.trips import TripCreate
from recommendation_system import engine
from recommendation_system.api.service import current_budget
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.tests.fakes.places import FakePlacesClient, poi_id
from recommendation_system.tests.helpers import make_request, stop
from scheduling.trip_input_adapter import trip_json_to_generate_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def run(request, config):
    return asyncio.run(engine.generate(request, FakePlacesClient(config), config, now=NOW))


def trip(budget=None, **overrides):
    prefs = {"styles": ["museums", "sightseeing"], "pace": "packed"}
    if budget is not None:
        prefs["budgetUsd"] = budget
    return make_request(departure=stop("Chicago"), preferences=prefs, **overrides)


def test_every_visit_and_suggestion_is_priced(config):
    result = run(trip(), config)
    visits = [a for d in result.days for a in d.activities]
    assert visits and all(a.estimated_cost_usd is not None and a.cost_note for a in visits)
    assert all(r.estimated_cost_usd is not None for r in result.recommendations)
    summary = result.budget
    assert summary is not None and summary.status == "no_budget"
    assert summary.transport.kind == "flight" and summary.transport.origin == "Chicago"
    # A place to stay counts too: the traveler's share of a mid-range room there, over the plan's nights.
    assert summary.lodging_usd is not None and summary.lodging_usd > 0 and not summary.lodging_included
    assert summary.total_usd == pytest.approx(summary.transport.usd + summary.activities_usd + summary.meals_usd
                                              + summary.local_transit_usd + summary.lodging_usd)
    assert len(summary.days) == len(result.days)


def test_generous_budget_changes_nothing(config):
    plain, generous = run(trip(), config), run(trip(budget=100_000), config)
    assert [[a.place_id for a in d.activities] for d in generous.days] == \
           [[a.place_id for a in d.activities] for d in plain.days]
    assert generous.budget.status == "within" and not generous.budget.fitted


def test_tight_budget_is_met_with_cheaper_places(config):
    regular = run(trip(), config).budget.total_usd
    cheapest = run(trip(budget=1), config).budget.cheapest_plan_usd
    assert cheapest < regular  # the fake city has paid museums and free sights to choose between
    limit = (cheapest + regular) / 2
    fitted = run(trip(budget=limit), config)
    assert fitted.budget.status == "within" and fitted.budget.fitted
    assert fitted.budget.total_usd <= limit
    # Same days and pace: the plan is cheaper, not shorter.
    assert len(fitted.days) == 3
    assert all(sum(not a.is_meal for a in d.activities) == config.pace["packed"].activities_per_day
               for d in fitted.days if d.kind != "departure")  # the day home has nothing planned
    free = [r for r in fitted.recommendations if r.status == "scheduled" and r.estimated_cost_usd == 0
            and not r.category in config.meals.categories]
    assert any("budget" in reason for r in free for reason in r.reasons)


def test_unreachable_budget_keeps_the_plan_and_says_what_it_needs(config):
    regular = run(trip(), config)
    broke = run(trip(budget=100), config)
    assert [[a.place_id for a in d.activities] for d in broke.days] == \
           [[a.place_id for a in d.activities] for d in regular.days]
    summary = broke.budget
    assert summary.status == "over" and not summary.fitted
    assert summary.cheapest_plan_usd is not None and 100 < summary.cheapest_plan_usd <= summary.total_usd
    assert "getting there alone" in summary.message and f"${summary.cheapest_plan_usd:,.0f}" in summary.message


def test_must_visits_are_never_traded_for_cheaper_places(config):
    result = run(trip(budget=1, mustVisit=[{"placeId": poi_id("Casa Batlló"), "name": "Casa Batlló"}]), config)
    batllo = next(a for d in result.days for a in d.activities if a.name == "Casa Batlló")
    assert batllo.must_visit and batllo.estimated_cost_usd > 0


def test_budget_only_replans(config):
    """A budget change re-plans from the stored search: it isn't part of the search fingerprint."""
    from recommendation_system.search import search_fingerprint
    assert search_fingerprint(trip(), config) == search_fingerprint(trip(budget=900), config)


def test_edits_are_added_up_again(config):
    result = run(trip(budget=5000), config)
    latest = {"budget": result.budget.model_dump(by_alias=True, mode="json"), "transitPerDayUsd": result.transit_per_day}
    first = result.days[0]
    paid = next(a for a in first.activities if not a.is_meal and (a.estimated_cost_usd or 0) > 0)
    edit = {"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time, "endTime": a.end_time}
        for a in d.activities if a is not paid]} for d in result.days]}
    days, _ = apply_plan_edits(result.days, result.recommendations, PlanEditRequest.model_validate(edit), config)
    after = current_budget(latest, days)
    assert after is not None
    assert after.total_usd == pytest.approx(result.budget.total_usd - paid.estimated_cost_usd)


def test_a_meal_moved_to_dinner_costs_dinner(config):
    result = run(trip(), config)
    day = result.days[0]
    breakfast = next(a for a in day.activities if a.is_meal and a.place_id and a.start_time < "10:00")
    edit = {"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal,
         "startTime": "22:00" if a is breakfast else a.start_time, "endTime": "22:45" if a is breakfast else a.end_time}
        for a in sorted(d.activities, key=lambda a: "22:00" if a is breakfast else a.start_time)]}
        for d in result.days]}
    days, _ = apply_plan_edits(result.days, result.recommendations, PlanEditRequest.model_validate(edit), config)
    moved = next(a for a in days[0].activities if a.place_id == breakfast.place_id)
    assert moved.estimated_cost_usd > breakfast.estimated_cost_usd and "dinner" in moved.cost_note


def test_stored_trip_passes_budget_and_departure(config):
    request = trip_json_to_generate_request({
        "tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-04",
        "primaryDestination": "Barcelona, Spain", "primaryDestinationPlaceId": stop("Barcelona")["placeId"],
        "startingCity": "Chicago, IL, USA", "startingCityPlaceId": stop("Chicago")["placeId"],
        "preferences": {"budget": 2500},
    })
    assert request.preferences.budget_usd == 2500
    assert request.departure is not None and request.departure.name == "Chicago"
    road = trip_json_to_generate_request({
        "tripType": "road_trip", "startDate": "2026-11-02", "endDate": "2026-11-04",
        "startingCity": "Dallas", "startingCityPlaceId": stop("Dallas")["placeId"],
        "endingCity": "Durango", "endingCityPlaceId": stop("Durango")["placeId"], "preferences": {"budget": "$1,200"},
    })
    assert road.departure is None and road.preferences.budget_usd == 1200


@pytest.mark.parametrize("budget, ok", [(10, False), (174, False), (175, True), (4500, True)])
def test_trip_budget_must_be_plannable(budget, ok):
    body = {"name": "Week away", "tripType": "destination", "startDate": "2026-06-15", "endDate": "2026-06-21",
            "primaryDestination": "Barcelona", "preferences": {"budget": budget}}
    if ok:
        TripCreate.model_validate(body)
    else:
        with pytest.raises(ValueError, match="too low to plan 7 days"):
            TripCreate.model_validate(body)


def test_budget_can_be_changed_by_owners_and_editors_only(monkeypatch):
    from datetime import date

    from fastapi.testclient import TestClient

    from app import dependencies
    from app.firebase import get_db
    from app.main import app
    from app.schemas.trips import TripOut
    from app.schemas.users import UserOut
    from recommendation_system.api import router as plan_router

    user = UserOut(uid="uid-1", username="ryan_s", email="uid-1@example.com", auth_provider="password",
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))

    def stored(role: str, budget: float = 3000) -> TripOut:
        return TripOut.model_validate({
            "id": "trip-1", "name": "Barcelona", "tripType": "destination", "startDate": date(2026, 11, 2),
            "endDate": date(2026, 11, 4), "isRoundTrip": False, "visibility": "private", "destinationSummary": "Barcelona",
            "preferences": {"budget": budget}, "createdAt": NOW, "updatedAt": NOW,
            "tripMembers": {"uid-1": {"role": role, "joinedAt": NOW}},
        })

    saved: dict[str, float] = {}
    monkeypatch.setattr(plan_router.trips_repo, "set_budget",
                        lambda db, trip_id, budget, expected_version, updated_by: saved.update(budget=budget) or stored("owner", budget))
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: None
    api = TestClient(app)
    try:
        monkeypatch.setattr(plan_router.trips_repo, "get_trip", lambda db, trip_id: stored("viewer"))
        assert api.put("/trips/trip-1/budget?expectedVersion=0", json={"budget": 2000}).status_code == 403
        assert saved == {}

        monkeypatch.setattr(plan_router.trips_repo, "get_trip", lambda db, trip_id: stored("owner"))
        res = api.put("/trips/trip-1/budget?expectedVersion=0", json={"budget": 30})  # 3 days needs at least $75
        assert res.status_code == 422 and res.json()["error"]["code"] == "BUDGET_TOO_LOW"
        assert "at least $75" in res.json()["error"]["message"] and saved == {}

        res = api.put("/trips/trip-1/budget?expectedVersion=0", json={"budget": 2000})
        assert res.status_code == 200, res.text
        assert saved == {"budget": 2000} and res.json()["preferences"]["budget"] == 2000
    finally:
        app.dependency_overrides.clear()


def test_people_sharing_rooms_each_pay_their_share(config):
    alone = run(trip(), config).budget
    shared = run(trip(travelers=4, rooms=2), config).budget
    assert alone is not None and shared is not None
    assert shared.lodging_usd == pytest.approx(alone.lodging_usd / 2, abs=0.01)  # two to a room
    assert (shared.travelers, shared.rooms) == (4, 2)


def test_fitting_counts_the_place_to_stay(config):
    # A budget the plan fits without its room but not with it: the planner leans on cheaper places to make up for it.
    plain = run(trip(), config).budget
    without_room = plain.total_usd - plain.lodging_usd
    tight = run(trip(budget=round(without_room + plain.lodging_usd * 0.97)), config).budget
    assert tight is not None
    assert tight.lodging_usd == plain.lodging_usd  # fitting can't change the room
    assert tight.fitted or tight.status == "over"


def test_the_trips_hotel_price_is_planned_with(config):
    priced = run(trip(real_room_stay_usd=200.0), config).budget
    assert priced is not None and priced.lodging_included and priced.lodging_usd == 200
