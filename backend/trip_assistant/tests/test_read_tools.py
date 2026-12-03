"""The read-only tools on the fixture Paris trip, and whole turns that use them through the route."""

import asyncio
import json
from collections.abc import Mapping
from datetime import date
from typing import Any

import pytest

from app.main import app
from trip_assistant.api.dependencies import get_tool_registry
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.fake import reply, tool_calls
from trip_assistant.llm.types import ToolCall
from trip_assistant.prompts.context_block import render_trip_section
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import Harness, parse_sse
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry

REGISTRY = ToolRegistry(READ_TOOLS)


def _ctx(days: Any = None, latest: Any = "default", today: date = date(2026, 10, 30)) -> ToolContext:
    snap = build_snapshot(fx.trip(), fx.days() if days is None else days, fx.latest() if latest == "default" else latest)
    return ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", snapshot=snap, today=today,
                       preloaded_places=fx.recommendations())


def _call(name: str, args: Mapping[str, object], ctx: ToolContext | None = None) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx or _ctx()))
    assert result.ok, result.content
    return json.loads(result.content)


def test_every_tool_is_read_only_and_in_a_stable_order() -> None:
    assert all(tool.read_only for tool in READ_TOOLS)
    assert [spec.name for spec in REGISTRY.specs()] == [
        "get_day", "find_in_itinerary", "get_place_details", "places_near", "get_suggestions", "get_weather",
        "get_budget", "get_trip_details", "get_route", "get_travel_time", "check_schedule", "get_flight",
        "search_places", "get_hotel", "read_shared_file", "find_events"]


def test_first_stop_on_day_3_and_when() -> None:
    """Asking about day 3 returns its first stop with the time and cost from the plan."""
    day = _call("get_day", {"day": 3})
    assert day["found"] is True and day["date"] == "2026-11-04"
    assert day["items"][0] == {"place_id": "p_rodin", "name": "Musée Rodin", "category": "museum",
                               "start": "10:00", "end": "11:30", "cost_estimate_usd": 14.0}


def test_a_day_the_trip_does_not_have() -> None:
    assert _call("get_day", {"day": 9}) == {"found": False, "note": "This trip has no day 9; it has days [1, 2, 3]."}


@pytest.mark.parametrize("state", ["not_generated", "placeholder"])
def test_no_real_plan_is_said_plainly(state: str) -> None:
    """With no itinerary or only a placeholder, every lookup says so instead of making up an answer."""
    if state == "not_generated":
        ctx = _ctx(days=[], latest=None)
    else:
        latest = fx.latest()
        latest["stops"][0]["location"] = {"lat": 39.8283, "lng": -98.5795}
        ctx = _ctx(latest=latest)
    for name, args in (("get_day", {"day": 1}), ("find_in_itinerary", {"query": "museum"}),
                       ("places_near", {"day": 1}), ("get_weather", {"day": 1})):
        result = _call(name, args, ctx)
        assert result["found"] is False and ("no itinerary" in result["note"] or "placeholder" in result["note"])


def test_find_by_name_category_and_meal() -> None:
    """Itinerary search finds stops by name, by category (museums) and by meal (dinner), and says when nothing matches."""
    orsay = _call("find_in_itinerary", {"query": "orsay"})
    assert orsay["matches"] == [{"day": 1, "date": "2026-11-02", "start": "15:00", "end": "17:00",
                                 "place_id": "p_orsay", "name": "Musée d'Orsay", "category": "museum"}]
    museums = _call("find_in_itinerary", {"query": "Museum"})
    assert [m["place_id"] for m in museums["matches"]] == ["p_louvre", "p_orsay", "p_rodin"]
    dinner = _call("find_in_itinerary", {"query": "dinner"})
    assert [(m["day"], m["start"], m["name"]) for m in dinner["matches"]] == [(2, "19:00", "Dinner Place")]
    assert _call("find_in_itinerary", {"query": "opera"})["found"] is False


def test_place_details_from_the_itinerary_or_the_trips_places() -> None:
    louvre = _call("get_place_details", {"place_id": "p_louvre"})
    assert louvre["on_itinerary"] == [{"day": 1, "start": "09:00", "end": "11:30"}]
    assert louvre["opening_hours"] == "We-Mo 09:00-18:00"
    bar = _call("get_place_details", {"place_id": "p_latebar"})
    assert bar["found"] is True and bar["address"] == "1 Rue de Rivoli" and "on_itinerary" not in bar
    # Excluded by the traveler: as if it didn't exist.
    assert _call("get_place_details", {"place_id": "p_excluded"})["found"] is False


def test_place_details_by_name() -> None:
    """Place details can be looked up by name: itinerary places win, vague names list matches, excluded places stay hidden."""
    bar = _call("get_place_details", {"name": "late bar"})
    assert bar["found"] is True and bar["place_id"] == "p_latebar" and bar["opening_hours"] == "Mo-Su 18:00-02:00"
    louvre = _call("get_place_details", {"name": "Louvre"})
    assert louvre["place_id"] == "p_louvre"  # on the itinerary: preferred over the same place among the others
    several = _call("get_place_details", {"name": "musée"})
    assert several["found"] is False and {m["place_id"] for m in several["matches"]} >= {"p_orsay", "p_rodin"}
    assert _call("get_place_details", {"name": "Tourist Trap Diner"})["found"] is False  # excluded
    assert _call("get_place_details", {})["note"] == "Give a place_id or a name."


def test_whats_open_near_where_i_am_on_day_1_at_six_thirty() -> None:
    result = _call("places_near", {"day": 1, "time": "18:30"})
    assert result["near"] == "Musée d'Orsay (day 1, 15:00)"
    assert result["when"] == "Monday 2026-11-02 at 18:30"
    names = [p["name"] for p in result["places"]]
    assert "Late Bar" in names and "Closed Mondays Gallery" not in names
    assert all("distance_km" in p and p["hours_that_day"] for p in result["places"])


def test_near_a_place_uses_the_day_it_is_visited() -> None:
    result = _call("places_near", {"place_id": "p_louvre", "time": "18:30", "categories": ["nightlife"]})
    assert result["when"] == "Monday 2026-11-02 at 18:30"
    assert [p["name"] for p in result["places"]] == ["Late Bar"]


def test_near_needs_a_day_or_a_place() -> None:
    assert _call("places_near", {})["note"] == "Say which day, or which place on the itinerary, to search near."


def test_suggestions_pair_better_places_with_the_stops_they_beat() -> None:
    result = _call("get_suggestions", {})
    swaps = [(x["add"]["name"], x["instead_of"]["name"]) for x in result["swap_ideas"]]
    # Sainte-Chapelle (4.7) beats Musée d'Orsay (4.6) on its own day 1; the gallery (4.4) beats only Musée Rodin
    # (3.7, day 3). Each planned stop is offered once.
    assert swaps == [("Sainte-Chapelle", "Musée d'Orsay"), ("Closed Mondays Gallery", "Musée Rodin")]
    assert result["swap_ideas"][0]["same_day"] is True and result["swap_ideas"][1]["same_day"] is False
    # Fine additions that don't beat any planned stop (fair fit), best first; meals aren't offered unless asked for.
    also = [x["name"] for x in result["also_worth_a_look"]]
    assert also == ["Late Bar", "Marché Saint-Honoré", "Musée du Minor"]
    for absent in ("Café Sans Heures", "Tourist Trap Diner", "Gone Bakery", "Hôtel du Louvre", "Louvre Museum"):
        assert absent not in also and absent not in [s for s, _ in swaps]
    chapel = result["swap_ideas"][0]["add"]
    assert chapel["fit"] == "excellent" and chapel["fame"] == "covered by 48 Wikipedia language editions"
    assert chapel["where"] == "about 720 m from day 1's stops"
    assert "fit_score" not in json.dumps(result)  # words, not numbers
    # The must-visit Louvre and meals are never swap candidates.
    assert [p["name"] for p in result["lowest_fit_planned_stops"]] == ["Musée Rodin", "Musée d'Orsay", "Eiffel Tower"]
    assert "Additional Activities" in result["how_to_change"]


def test_suggestions_for_a_day_or_a_kind_of_place() -> None:
    day3 = _call("get_suggestions", {"day": 3})
    assert all(x["add"]["near_day"] == 3 for x in day3["swap_ideas"])
    assert all(x["near_day"] == 3 for x in day3["also_worth_a_look"])
    assert [p["name"] for p in day3["lowest_fit_planned_stops"]] == ["Musée Rodin"]
    bars = _call("get_suggestions", {"categories": ["nightlife"]})
    assert [x["name"] for x in bars["also_worth_a_look"]] == ["Late Bar"] and bars["swap_ideas"] == []
    assert _call("get_suggestions", {"day": 9})["found"] is False


def test_weather_and_budget() -> None:
    """Weather comes from the stored forecast (or says there is none), and the budget says when costs weren't estimated."""
    weather = _call("get_weather", {"day": 1})
    assert weather["weather"]["condition"] == "Light rain"
    missing = _call("get_weather", {"day": 2})  # no stored forecast and no weather service
    assert missing["found"] is False
    assert _call("get_budget", {}) == {"budget_usd_per_traveler": 1500.0, "plan_costs": "not estimated for this plan"}


def test_bad_arguments_are_explained() -> None:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", "places_near", '{"day": 1, "time": "6pm"}'), _ctx()))
    assert not result.ok and "time" in result.content


def test_trip_section_is_rendered_once_per_plan_version() -> None:
    snap = build_snapshot(fx.trip(), fx.days(), fx.latest())
    first = render_trip_section(snap)
    assert render_trip_section(build_snapshot(fx.trip(), fx.days(), fx.latest())) is first
    assert first.splitlines()[:5] == [
        "Name: Paris Long Weekend",
        "Type: destination trip; stops: Paris",
        "Dates: 2026-11-02 to 2026-11-04 (3 days)",
        "Pace: moderate",
        "Budget: $1,500 per traveler",
    ]
    assert "Not to suggest: Tourist Trap Diner" in first
    days = fx.days()
    days[2].activities[0].start_time = "10:30"
    assert render_trip_section(build_snapshot(fx.trip(), days, fx.latest())) != first


def _done_content(harness: Harness, conversation_id: str, question: str) -> str:
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": question})
    events = parse_sse(response.text)
    assert events[-1][0] == "done", events
    message = events[-1][1]["message"]
    assert isinstance(message, dict)
    return str(message["content"])


def test_a_turn_answers_from_the_tool_and_keeps_only_real_links(harness: Harness) -> None:
    app.dependency_overrides[get_tool_registry] = lambda: REGISTRY
    harness.llm.scripts = [
        tool_calls(("get_day", '{"day": 3}')),
        reply("Your first stop on day 3 is [[place:p_rodin|Musée Rodin]] at 10:00, "
              "then maybe [[place:made_up|Somewhere Else]]."),
    ]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])

    content = _done_content(harness, conversation_id, "What's my first stop on day 3 and when?")

    assert content == "Your first stop on day 3 is [[place:p_rodin|Musée Rodin]] at 10:00, then maybe Somewhere Else."
    tool_message = harness.llm.calls[1].messages[-1]
    assert tool_message.role == "tool" and '"name":"Musée Rodin"' in (tool_message.content or "")
    # The system prompt carries the trip section; tools are offered on every call.
    assert "Days:\n- Day 1 (Mon 2026-11-02, Paris)" in (harness.llm.calls[0].messages[0].content or "")
    # Every tool but read_shared_file, which only comes with a shared file.
    assert [len(call.tools) for call in harness.llm.calls] == [15, 15]


def test_links_to_places_a_tool_returned_are_kept(harness: Harness) -> None:
    app.dependency_overrides[get_tool_registry] = lambda: REGISTRY
    harness.llm.scripts = [
        tool_calls(("places_near", '{"day": 1, "time": "18:30", "categories": ["nightlife"]}')),
        reply("[[place:p_latebar|Late Bar]] is 120 m away and open 18:00-02:00."),
    ]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    content = _done_content(harness, conversation_id, "Any bars open near me on day 1 at 6:30pm?")
    assert content == "[[place:p_latebar|Late Bar]] is 120 m away and open 18:00-02:00."


def test_a_linked_place_can_be_fetched_for_its_card(harness: Harness, monkeypatch: pytest.MonkeyPatch) -> None:
    by_id = {r.place_id: r for r in fx.recommendations()}
    monkeypatch.setattr("recommendation_system.storage.repository.load_recommendation",
                        lambda db, trip_id, place_id: by_id.get(place_id))
    # A nearby place an answer found that the trip doesn't have (TomTom's), saved for its card.
    live = by_id["p_latebar"].model_copy(update={"place_id": "tomtom:ab-1_C", "name": "Bar Nou"})
    monkeypatch.setattr("trip_assistant.api.router.load_live_place",
                        lambda db, trip_id, place_id: live if place_id == live.place_id else None)
    found = harness.client.get("/trips/trip-1/assistant/places/p_minor")
    assert found.status_code == 200 and found.json()["name"] == "Musée du Minor"
    tomtom = harness.client.get("/trips/trip-1/assistant/places/tomtom%3Aab-1_C")
    assert tomtom.status_code == 200 and tomtom.json()["name"] == "Bar Nou"
    assert harness.client.get("/trips/trip-1/assistant/places/p_nowhere").status_code == 404
    harness.as_user("outsider-1")
    assert harness.client.get("/trips/trip-1/assistant/places/p_minor").status_code == 403


def test_suggestions_for_a_day_widen_to_the_whole_trip_rather_than_say_none(monkeypatch: pytest.MonkeyPatch) -> None:
    from trip_assistant.tools.read import suggestions

    monkeypatch.setattr(suggestions, "NEAR_DAY_KM", {"explore": 0.05, "transit": 0.05})  # nothing is "near" day 2
    out = _call("get_suggestions", {"day": 2, "categories": ["nightlife"]})
    assert out["found"] is True
    assert [s["add"]["name"] if "add" in s else s["name"] for s in [*out["swap_ideas"], *out["also_worth_a_look"]]] == [
        "Late Bar"]
    assert "None of these is near day 2" in out["note"]
