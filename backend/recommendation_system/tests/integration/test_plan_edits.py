import asyncio
from datetime import datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.errors import PlanEditInvalid
from app.firebase import get_db
from app.main import app
from app.schemas.users import UserOut
from recommendation_system import engine
from recommendation_system.api import router as plan_router
from recommendation_system.api import service
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


@pytest.fixture
def generated(config):
    return asyncio.run(engine.generate(make_request(), FakePlacesClient(config), config, now=NOW))


def as_edit(days) -> dict[str, Any]:
    """The plan as the client would send it back, unchanged."""
    return {"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time, "endTime": a.end_time}
        for a in d.activities]} for d in days]}


def visits(edit: dict[str, Any], day: int) -> list[dict[str, Any]]:
    return edit["days"][day]["activities"]


def apply(generated, edit, config):
    return apply_plan_edits(generated.days, generated.recommendations, PlanEditRequest.model_validate(edit), config)


def test_unchanged_plan_round_trips(generated, config):
    days, changed = apply(generated, as_edit(generated.days), config)
    assert [[a.place_id for a in d.activities] for d in days] == [[a.place_id for a in d.activities] for d in generated.days]
    assert changed == []


def test_add_a_suggested_place_between_two_visits_and_remove_another(generated, config):
    edit = as_edit(generated.days)
    day = visits(edit, 0)
    suggested = next(r for r in generated.recommendations if r.status == "suggested" and r.category not in config.meals.categories)
    removed = next(v for v in day[1:] if v["placeId"] and not v["isMeal"])
    day.remove(removed)
    first = day[0]
    day.insert(1, {"placeId": suggested.place_id, "name": suggested.name, "startTime": first["endTime"], "endTime": "23:00"})
    for later in day[2:]:  # pushed back after the new visit
        later["startTime"], later["endTime"] = "23:10", "23:50"

    days, changed = apply(generated, edit, config)
    added = days[0].activities[1]
    assert added.place_id == suggested.place_id and added.name == suggested.name
    assert added.summary == suggested.summary and added.location == suggested.location  # rebuilt from the store
    assert (added.start_time, added.end_time) == (first["endTime"], "23:00")
    status = {r.place_id: r for r in changed}
    assert status[suggested.place_id].status == "scheduled"
    assert status[suggested.place_id].scheduled_date == generated.days[0].date
    assert status[removed["placeId"]].status == "suggested"
    assert status[removed["placeId"]].scheduled_date is None


def test_move_a_visit_to_another_day_recomputes_travel(generated, config):
    edit = as_edit(generated.days)
    moved = next(v for v in visits(edit, 0) if v["placeId"] and not v["isMeal"])
    visits(edit, 0).remove(moved)
    visits(edit, 1).append({**moved, "startTime": "22:00", "endTime": "22:45"})

    days, changed = apply(generated, edit, config)
    last = days[1].activities[-1]
    assert last.place_id == moved["placeId"] and last.start_time == "22:00"
    assert last.weather is None  # its forecast was for the old time
    assert last.travel_minutes_from_previous >= 0
    assert [r.scheduled_date for r in changed if r.place_id == moved["placeId"]] == [generated.days[1].date]


@pytest.mark.parametrize("break_it, message", [
    (lambda e: e["days"].pop(), "plan changed"),
    (lambda e: visits(e, 0).append({**visits(e, 0)[0], "startTime": "23:00", "endTime": "23:30"}), "twice"),
    (lambda e: visits(e, 0).append({"placeId": "osm_N1", "name": "Made up", "startTime": "23:00", "endTime": "23:30"}),
     "isn't one of this trip's places"),
    (lambda e: visits(e, 0).append({"name": "Free drinks", "startTime": "23:00", "endTime": "23:30"}), "isn't part of"),
    (lambda e: visits(e, 0).reverse(), "time order"),
])
def test_edits_that_dont_fit_the_plan_are_refused(generated, config, break_it, message):
    edit = as_edit(generated.days)
    break_it(edit)
    with pytest.raises(PlanEditInvalid, match=message):
        apply(generated, edit, config)


def test_a_visit_must_end_after_it_starts():
    with pytest.raises(ValueError, match="must end after it starts"):
        PlanEditRequest.model_validate({"days": [{"date": "2026-11-02", "activities": [
            {"placeId": "wd_Q1", "name": "Backwards", "startTime": "10:00", "endTime": "09:00"}]}]})


class _Member:
    def __init__(self, role: str) -> None:
        self.role = role


class _Trip:
    def __init__(self, members: dict[str, str]) -> None:
        self.trip_members = {uid: _Member(role) for uid, role in members.items()}


def test_only_owners_and_editors_can_edit_the_plan(generated, monkeypatch):
    user = UserOut(uid="uid-1", username="ryan_s", email="uid-1@example.com", auth_provider="password",
                   created_at=datetime(2026, 1, 1, tzinfo=timezone.utc))
    saved: dict[str, Any] = {}
    monkeypatch.setattr(service.repo, "load_latest", lambda db, trip_id: {"status": "complete"})
    monkeypatch.setattr(service.repo, "load_days", lambda db, trip_id: generated.days)
    monkeypatch.setattr(service.repo, "load_recommendations", lambda db, trip_id: generated.recommendations)
    monkeypatch.setattr(service.repo, "save_plan_edits",
                        lambda db, trip_id, days, recs: saved.update(days=days, recs=recs))
    app.dependency_overrides[dependencies.require_profile] = lambda: user
    app.dependency_overrides[get_db] = lambda: None
    api = TestClient(app)
    try:
        monkeypatch.setattr(plan_router.trips_repo, "get_trip", lambda db, trip_id: _Trip({"uid-1": "viewer"}))
        assert api.put("/trips/trip-1/plan/days", json=as_edit(generated.days)).status_code == 403
        assert saved == {}

        monkeypatch.setattr(plan_router.trips_repo, "get_trip", lambda db, trip_id: _Trip({"uid-1": "owner"}))
        res = api.put("/trips/trip-1/plan/days", json=as_edit(generated.days))
        assert res.status_code == 200, res.text
        assert [d["date"] for d in res.json()] == [d.date.isoformat() for d in generated.days]
        assert len(saved["days"]) == len(generated.days)

        bad = as_edit(generated.days)
        visits(bad, 0).append({"placeId": "osm_N1", "name": "Made up", "startTime": "23:00", "endTime": "23:30"})
        res = api.put("/trips/trip-1/plan/days", json=bad)
        assert res.status_code == 422
        assert res.json()["error"]["code"] == "PLAN_EDIT_INVALID"
    finally:
        app.dependency_overrides.clear()
