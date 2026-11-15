"""Who put each visit in the plan (Activity.source): the planner, or a traveler by hand, a swap or the assistant. Set on
the server only; a visit stored before the field existed reads as the planner's."""

from __future__ import annotations

import asyncio
import json
from datetime import date, datetime, timezone
from typing import Any
from unittest.mock import MagicMock

import pytest

from recommendation_system import engine
from recommendation_system.schemas import Day
from recommendation_system.scheduling.edits import apply_plan_edits
from recommendation_system.schemas.plan_edit import PlanEditRequest
from recommendation_system.storage import repository as plan_repo
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request, road_trip_request
from recommendation_system.tests.integration.test_generation_failure_api import Trip, _body

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def _edit(days: list[Day]) -> dict[str, Any]:
    """The plan as the client sends it back (it never sends a source)."""
    return {"days": [{"date": d.date.isoformat(), "activities": [
        {"placeId": a.place_id, "name": a.name, "isMeal": a.is_meal, "startTime": a.start_time, "endTime": a.end_time}
        for a in d.activities]} for d in days]}


def _sources(days: list[Day]) -> dict[str, str]:
    return {a.place_id or a.name: a.source for d in days for a in d.activities}


@pytest.mark.parametrize("request_of", [make_request, road_trip_request], ids=["destination", "road_trip"])
def test_the_planner_marks_every_visit_it_makes(config, request_of):
    result = asyncio.run(engine.generate(request_of(), FakePlacesClient(config), config, now=NOW))
    visits = [a for d in result.days for a in d.activities]
    assert visits and any(a.is_meal for a in visits)
    assert {a.source for a in visits} == {"planner"}
    stored = result.days[0].model_dump(by_alias=True, mode="json")["activities"][0]
    assert stored["source"] == "planner"  # written out with the plan, not only implied


def test_a_visit_stored_before_sources_existed_reads_as_the_planners(config):
    result = asyncio.run(engine.generate(make_request(), FakePlacesClient(config), config, now=NOW))
    doc = result.days[0].model_dump(by_alias=True, mode="json")
    for visit in doc["activities"]:
        del visit["source"]
    assert {a.source for a in Day.model_validate(doc).activities} == {"planner"}


def test_added_and_swapped_places_are_the_travelers_and_the_rest_keep_their_source(config):
    result = asyncio.run(engine.generate(make_request(), FakePlacesClient(config), config, now=NOW))
    suggested = [r for r in result.recommendations
                 if r.status == "suggested" and r.category not in config.meals.categories]
    edit = _edit(result.days)
    first, second = edit["days"][0]["activities"], edit["days"][1]["activities"]
    # Added at the end of day 1, and a swap on day 2: a planned visit replaced by a suggestion in the same slot.
    first.append({"placeId": suggested[0].place_id, "name": suggested[0].name, "startTime": "22:00", "endTime": "22:45"})
    swapped_out = next(i for i, v in enumerate(second) if v["placeId"] and not v["isMeal"])
    second[swapped_out] = {**second[swapped_out], "placeId": suggested[1].place_id, "name": suggested[1].name}
    # A planned visit moved to another day keeps the planner as its source.
    moved = next(v for v in first[1:] if v["placeId"] and not v["isMeal"])
    first.remove(moved)
    edit["days"][2]["activities"].append({**moved, "startTime": "22:00", "endTime": "22:45"})

    days, _ = apply_plan_edits(result.days, result.recommendations, PlanEditRequest.model_validate(edit), config,
                               check_hours=False)
    sources = _sources(days)
    assert sources[suggested[0].place_id] == "user"
    assert sources[suggested[1].place_id] == "user"
    assert sources[moved["placeId"]] == "planner"
    assert [s for p, s in sources.items() if p not in (suggested[0].place_id, suggested[1].place_id)] == \
        ["planner"] * (len(sources) - 2)

    # Saved and edited again (nothing changed): every visit keeps the source it has.
    again, _ = apply_plan_edits(days, result.recommendations, PlanEditRequest.model_validate(_edit(days)), config)
    assert _sources(again) == sources


def test_the_assistants_added_and_swapped_places_are_the_travelers():
    from trip_assistant.context.snapshot import build_snapshot
    from trip_assistant.llm.types import ToolCall
    from trip_assistant.tests import trip_fixtures as fx
    from trip_assistant.tools.read import READ_TOOLS
    from trip_assistant.tools.registry import ToolContext, ToolRegistry
    from trip_assistant.tools.write import WRITE_TOOLS

    registry = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)
    ctx = ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(),
                      snapshot=build_snapshot(fx.trip(), fx.days(), fx.latest()), today=date(2026, 10, 30),
                      preloaded_places=fx.recommendations())
    ops = [{"op": "add", "new_place": "Sainte-Chapelle", "day": 2},
           {"op": "replace", "stop": "p_rodin", "new_place": "p_monclosed"}]  # a swap on day 3 (Wednesday)
    result = asyncio.run(registry.dispatch(
        ToolCall("c1", "propose_plan_change", json.dumps({"ops": ops})), ctx))
    assert result.ok and json.loads(result.content)["ok"] is True, result.content

    assert ctx.change_draft.days is not None
    sources = {a.name: a.source for d in ctx.change_draft.days for a in d.activities}
    assert sources["Sainte-Chapelle"] == "user" and sources["Closed Mondays Gallery"] == "user"
    assert "Musée Rodin" not in sources
    assert sources["Eiffel Tower"] == "planner" and sources["Louvre Museum"] == "planner"


def test_a_place_added_through_the_edit_route_is_stored_as_the_travelers(emulator_db):
    trip = Trip(emulator_db, f"source-{datetime.now(timezone.utc).timestamp():.0f}-{id(emulator_db)}")
    try:
        assert trip.generate(_body(make_request())).status_code == 200
        days = plan_repo.load_days(emulator_db, trip.id)
        added = next(r for r in plan_repo.load_recommendations(emulator_db, trip.id, "suggested")
                     if r.category not in trip_config().meals.categories)
        edit = _edit(days)
        edit["days"][0]["activities"].append(
            {"placeId": added.place_id, "name": added.name, "startTime": "22:00", "endTime": "22:45"})
        res = trip.api.put(f"/trips/{trip.id}/plan/days?expectedVersion={trip.version}", json=edit)
        assert res.status_code == 200, res.text
        assert {a["placeId"] or a["name"]: a["source"] for d in res.json()["days"] for a in d["activities"]} \
            == {**{k: "planner" for k in _sources(days)}, added.place_id: "user"}

        stored = emulator_db.collection("trips").document(trip.id).collection("days") \
            .document(days[0].date.isoformat()).get().to_dict()
        assert {a["placeId"]: a["source"] for a in stored["activities"] if a["placeId"]}[added.place_id] == "user"
        plan = trip.api.get(f"/trips/{trip.id}/plan").json()
        assert {a["source"] for d in plan["days"] for a in d["activities"]} == {"planner", "user"}
    finally:
        from app.main import app

        app.dependency_overrides.clear()


def trip_config():
    from recommendation_system.config import get_recommender_config

    return get_recommender_config()
