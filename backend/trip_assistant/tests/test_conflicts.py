"""Conflict checks and alternatives (Story 10) on the fixture Paris trip: each conflict says exactly why, and every
alternative offered was checked to have none of the blocking ones. Then the card's options end to end: applying an
alternative discards the original, applying the original anyway discards the alternatives.

Day 1 (Mon, 60% rain): Louvre 09:00-11:30, Bistro Lunch 12:30-13:30, Musée d'Orsay 15:00-17:00 (closed Mondays).
Day 2 (Tue): Eiffel Tower 10:00-12:00, Dinner Place 19:00-20:15. Day 3 (Wed): Musée Rodin 10:00-11:30.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping, Sequence
from datetime import date
from typing import Any
from unittest.mock import MagicMock

from recommendation_system.schemas import Day, Recommendation
from recommendation_system.schemas.budget import BudgetSummary, TransportCost
from trip_assistant.conflicts.check import BLOCKING, check_change_set
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.fake import reply, tool_calls
from trip_assistant.llm.types import ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import TRIP_ID, Harness, parse_sse
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write import WRITE_TOOLS

REGISTRY = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)
GARDEN = fx._rec("p_garden", "Tuileries Garden", "park", (48.8635, 2.3275), 12, score=4.0)


def _places(*extra: Recommendation) -> list[Recommendation]:
    return [*fx.recommendations(), GARDEN, *extra]


def _ctx(places: Sequence[Recommendation] | None = None, latest: Mapping[str, Any] | None = None) -> ToolContext:
    snap = build_snapshot(fx.trip(), fx.days(), dict(latest or fx.latest()))
    return ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(), snapshot=snap,
                       today=date(2026, 10, 30), preloaded_places=list(places or _places()),
                       search_places=fx.search_places, load_place=fx.load_place)


def _propose(ctx: ToolContext, *ops: Mapping[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", "propose_plan_change", json.dumps({"ops": list(ops)})), ctx))
    out = json.loads(result.content)
    assert out.get("ok") is True, out
    return out


def _kinds(ctx: ToolContext) -> list[str]:
    return [c.kind for c in ctx.change_draft.conflicts]


def _visits(days: Sequence[Day], number: int) -> list[tuple[str, str, str]]:
    day = next(d for d in days if d.day_index + 1 == number)
    return [(a.name, a.start_time, a.end_time) for a in day.activities]


def _no_blocking(ctx: ToolContext) -> None:
    """Every alternative offered really is free of the conflicts that matter."""
    snapshot = ctx.snapshot
    assert snapshot is not None
    for alternative in ctx.change_draft.alternatives:
        left = check_change_set(snapshot.days, alternative.days, latest=snapshot.latest)
        assert not [c for c in left if c.kind in BLOCKING], (alternative.label, left)


def test_a_place_closed_that_day_says_why_and_gets_a_day_it_is_open() -> None:
    ctx = _ctx()
    out = _propose(ctx, {"op": "move", "stop": "Louvre", "day": 2, "start": "14:00"})
    [closed] = [c for c in ctx.change_draft.conflicts if c.kind == "closed"]
    assert "Louvre Museum is closed on Tuesdays (Hours: We-Mo 09:00-18:00)" in closed.message
    assert "Day 2 is a Tuesday (Nov 3), so it would be closed when planned (14:00-" in closed.message
    assert closed.day == 2
    assert out["alternatives"] and "when it's open" in out["alternatives"][0]
    assert "day 3" in out["alternatives"][0]
    _no_blocking(ctx)


def test_too_little_time_between_stops_gives_the_minutes_and_a_later_start() -> None:
    ctx = _ctx()
    out = _propose(ctx, {"op": "move", "stop": "Orsay", "day": 3, "start": "11:30"})
    [travel] = [c for c in ctx.change_draft.conflicts if c.kind == "travel"]
    needed = travel.detail["needed_min"]
    assert travel.detail["free_min"] == 0 and isinstance(needed, int) and needed > 0
    assert f"{needed}-min trip from Musée Rodin to Musée d'Orsay on Day 3, but only 0 min between them" in travel.message
    first = ctx.change_draft.alternatives[0]
    assert "leaving time to get there from Musée Rodin" in first.label
    orsay = next(v for v in _visits(first.days, 3) if v[0] == "Musée d'Orsay")
    assert orsay[1] > "11:30"
    _no_blocking(ctx)


def test_an_outdoor_stop_on_a_rainy_day_shows_the_forecast_and_offers_a_dry_day_and_a_place_indoors() -> None:
    ctx = _ctx()
    out = _propose(ctx, {"op": "add", "new_place": "Tuileries Garden", "day": 1, "start": "13:45", "minutes": 60})
    [rain] = [c for c in ctx.change_draft.conflicts if c.kind == "rain"]
    assert rain.message == ("Tuileries Garden is outdoors, and Day 1 has a 60% chance of rain around 13:45 "
                            "(light rain).")
    assert rain.detail == {"rain_chance_pct": 60}
    labels = out["alternatives"]
    assert any("on a day without rain forecast" in label for label in labels)
    assert any("instead of Tuileries Garden (indoors" in label for label in labels)
    _no_blocking(ctx)


def _with_budget(budget: float) -> dict[str, Any]:
    summary = BudgetSummary(budget_usd=budget, transport=TransportCost(kind="none"))
    return fx.latest(budget=summary.model_dump(by_alias=True, mode="json"), transitPerDayUsd=0)


def test_going_over_budget_says_by_how_much_and_offers_a_cheaper_place_nearby() -> None:
    # The plan costs $149 against $200; Sainte-Chapelle at $120 takes it to $269.
    pricey = fx._rec("p_sainte", "Sainte-Chapelle", "landmark", (48.8554, 2.3450), 10,
                     opening_hours="Mo-Su 09:00-19:00", score=4.7, estimated_cost_usd=120.0)
    cheap = fx._rec("p_tower_st", "Tour Saint-Jacques", "landmark", (48.8580, 2.3488), 13,
                    opening_hours="Mo-Su 09:00-20:00", score=3.9, estimated_cost_usd=15.0)
    places = [p for p in _places(cheap) if p.place_id != "p_sainte"] + [pricey]
    ctx = _ctx(places, _with_budget(200))
    out = _propose(ctx, {"op": "add", "new_place": "Sainte-Chapelle", "day": 3, "start": "13:00"})
    [budget] = [c for c in ctx.change_draft.conflicts if c.kind == "budget"]
    assert budget.message == "This puts the plan's estimated cost at $269, $69 over the $200 budget (it was $149)."
    assert budget.detail["over_usd"] == 69
    assert out["alternatives"] == ["Tour Saint-Jacques instead of Sainte-Chapelle (about $15 instead of $120, "
                                   "0.4 km away)"]
    _no_blocking(ctx)


def test_adding_several_places_over_budget_offers_the_change_without_the_costliest() -> None:
    # Seen live (2026-11-04): two sights added to a day went $19 over budget and no alternative was offered, since
    # neither had a cheaper place of its kind nearby. Leaving out the costlier one fits.
    pricey = fx._rec("p_opera", "Opera Garnier", "performing_arts", (48.8720, 2.3316), 10,
                     opening_hours="Mo-Su 10:00-22:00", score=4.5, estimated_cost_usd=48.0)
    sight = fx._rec("p_sainte", "Sainte-Chapelle", "landmark", (48.8554, 2.3450), 11,
                    opening_hours="Mo-Su 09:00-19:00", score=4.7, estimated_cost_usd=25.0)
    places = [p for p in _places() if p.place_id != "p_sainte"] + [pricey, sight]
    ctx = _ctx(places, _with_budget(200))  # the plan costs $149
    out = _propose(ctx, {"op": "add", "new_place": "Opera Garnier", "day": 3, "start": "13:00"},
                   {"op": "add", "new_place": "Sainte-Chapelle", "day": 3, "start": "15:00"})
    [budget] = [c for c in ctx.change_draft.conflicts if c.kind == "budget"]
    assert budget.detail["over_usd"] == 22
    # Either one left out fits ($174 or $197 of $200): the costlier one first.
    assert out["alternatives"] == ["Without Opera Garnier (about $48), keeping the rest",
                                   "Without Sainte-Chapelle (about $25), keeping the rest"]
    assert [name for name, _, _ in _visits(ctx.change_draft.alternatives[0].days, 3)] == [
        "Musée Rodin", "Sainte-Chapelle"]
    _no_blocking(ctx)


def test_a_change_without_conflicts_gets_no_alternatives() -> None:
    ctx = _ctx()
    out = _propose(ctx, {"op": "move", "stop": "Musée Rodin", "day": 3, "start": "14:00"})
    assert "alternatives" not in out and ctx.change_draft.alternatives == []


def test_a_booking_stays_put_and_a_planned_meal_at_that_time_gives_way() -> None:
    ctx = _ctx()
    out = _propose(ctx, {"op": "book", "new_place": "Septime", "day": 2, "start": "19:30", "end": "21:15"})
    # Story 12: the planned dinner it overlaps gives way in the proposal itself (no overlap left to warn about).
    assert "overlap" not in _kinds(ctx) and not out.get("alternatives")
    assert out["change_log"] == ["Book Septime on day 2, 19:30-21:15 instead of Dinner Place"]
    assert _visits(ctx.change_draft.days or (), 2) == [("Eiffel Tower", "10:00", "12:00"), ("Septime", "19:30", "21:15")]


# ---- the card's options end to end ----


def _proposal(harness: Harness) -> dict[str, Any]:
    harness.llm.scripts = [
        tool_calls(("propose_plan_change", '{"ops":[{"op":"move","stop":"Louvre","day":2,"start":"14:00"}]}')),
        reply("I'd move the Louvre to day 2, but it's closed on Tuesdays; day 3 works instead.")]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "Louvre on day 2"})
    change = next(data["change"] for name, data in parse_sse(response.text) if name == "change_set")
    assert change["alternatives"], change
    assert [c["kind"] for c in change["conflicts"]] == ["closed"]
    return change


def test_applying_an_alternative_discards_the_original(harness: Harness) -> None:
    change = _proposal(harness)
    alternative = change["alternatives"][0]
    card = harness.client.post(harness.change_url(alternative["id"], "apply"))
    assert card.status_code == 200, card.text
    assert card.json()["id"] == change["id"] and card.json()["status"] == "discarded"
    assert card.json()["alternatives"][0]["status"] == "applied"
    louvre_day = [d.day_index + 1 for d in harness.changes.plan(TRIP_ID)
                  for a in d.activities if a.name == "Louvre Museum"]
    assert louvre_day == [3]
    undone = harness.client.post(harness.change_url(alternative["id"], "undo"))
    assert undone.json()["alternatives"][0]["status"] == "undone"
    assert [a.name for a in harness.changes.plan(TRIP_ID)[0].activities][0] == "Louvre Museum"


def test_applying_the_original_anyway_discards_the_alternatives(harness: Harness) -> None:
    change = _proposal(harness)
    card = harness.client.post(harness.change_url(change["id"], "apply")).json()
    assert card["status"] == "applied"
    assert {a["status"] for a in card["alternatives"]} == {"discarded"}
    gone = harness.client.post(harness.change_url(change["alternatives"][0]["id"], "apply"))
    assert gone.status_code == 409


def test_discarding_the_original_discards_its_alternatives_and_the_chat_shows_them(harness: Harness) -> None:
    change = _proposal(harness)
    card = harness.client.post(harness.change_url(change["id"], "discard")).json()
    assert card["status"] == "discarded" and {a["status"] for a in card["alternatives"]} == {"discarded"}
    conversation = harness.client.get(harness.url()).json()[0]["id"]
    detail = harness.client.get(harness.url(f"/{conversation}")).json()
    shown = detail["messages"][-1]["change"]
    assert shown["id"] == change["id"] and len(shown["alternatives"]) == len(change["alternatives"])


def test_an_alternatives_label_leaves_out_steps_about_a_place_a_later_step_took_out() -> None:
    # Seen live (2026-11-04): "Teatro dell'Opera di Roma at 17:45 instead, ...; Without Teatro dell'Opera di Roma".
    pricey = fx._rec("p_opera", "Opera Garnier", "performing_arts", (48.8720, 2.3316), 10,
                     opening_hours="Mo-Su 10:00-22:00", score=4.5, estimated_cost_usd=48.0)
    sight = fx._rec("p_sainte", "Sainte-Chapelle", "landmark", (48.8554, 2.3450), 11,
                    opening_hours="Mo-Su 09:00-19:00", score=4.7, estimated_cost_usd=25.0)
    places = [p for p in _places() if p.place_id != "p_sainte"] + [pricey, sight]
    ctx = _ctx(places, _with_budget(200))
    # Right after Musée Rodin (ends 11:30) with no time to get there, and over budget.
    out = _propose(ctx, {"op": "add", "new_place": "Opera Garnier", "day": 3, "start": "11:30"},
                   {"op": "add", "new_place": "Sainte-Chapelle", "day": 3, "start": "15:00"})
    assert {"travel", "budget"} <= set(_kinds(ctx))
    for label in out["alternatives"]:
        assert not (label.startswith("Opera Garnier at") and "Without Opera Garnier" in label), label
    _no_blocking(ctx)


def test_the_budget_counts_each_travelers_share_of_the_trips_hotel_as_the_trip_page_does() -> None:
    # Seen live (2026-11-04): the trip page's tracker read $1,005 of $440 (plan and hotel), while the warning said the
    # change took the plan to $459. The budget is per traveler: the hotel ($480 for the stay, one room) is shared by
    # the trip's two members, $240 each, and both the page and the warning count that (Story S3-6).
    sight = fx._rec("p_sainte", "Sainte-Chapelle", "landmark", (48.8554, 2.3450), 11,
                    opening_hours="Mo-Su 09:00-19:00", score=4.7, estimated_cost_usd=25.0)
    places = [p for p in _places() if p.place_id != "p_sainte"] + [sight]
    trip = fx.trip_with_hotel()
    assert len(trip.trip_members) == 2
    snap = build_snapshot(trip, fx.days(), _with_budget(400))  # $149 plan + $240 room share = $389 of $400
    ctx = ToolContext(trip_id="trip-1", trip=trip, user_id="owner-1", db=MagicMock(), snapshot=snap,
                      today=date(2026, 10, 30), preloaded_places=places)
    _propose(ctx, {"op": "add", "new_place": "Sainte-Chapelle", "day": 3, "start": "13:00"})
    [budget] = [c for c in ctx.change_draft.conflicts if c.kind == "budget"]
    assert budget.message == ("This puts the trip's estimated cost per traveler, their room included, at $414, $14 "
                              "over the $400 budget (it was $389).")
    # The same change on the trip without a hotel is well within it.
    ctx = _ctx(places, _with_budget(400))
    _propose(ctx, {"op": "add", "new_place": "Sainte-Chapelle", "day": 3, "start": "13:00"})
    assert "budget" not in _kinds(ctx)


def test_a_place_closed_all_that_day_is_offered_only_slots_it_is_open_in() -> None:
    # Seen live (2026-11-06): "Forum Building at 20:30 that day instead, when it's open; Forum Building at 16:30 on
    # day 14 instead, ..." for a museum closed all Monday: no slot that day is open, and a step a later one moved
    # again doesn't belong in the label.
    ctx = _ctx()
    out = _propose(ctx, {"op": "add", "new_place": "Closed Mondays Gallery", "day": 1, "start": "10:00"})
    assert "closed" in _kinds(ctx)
    assert out["alternatives"]
    for label in out["alternatives"]:
        assert "that day" not in label, label
        assert label.count("Closed Mondays Gallery") == 1, label
    _no_blocking(ctx)


def test_rain_from_a_historical_average_says_so_rather_than_calling_it_a_forecast() -> None:
    """A day too far off for a forecast carries the month's historical average: the warning names it as that."""
    days = fx.days()
    assert days[0].weather is not None
    days[0] = days[0].model_copy(update={"weather": days[0].weather.model_copy(update={"is_historical_average": True})})
    snap = build_snapshot(fx.trip(), days, dict(fx.latest()))
    ctx = ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(), snapshot=snap,
                      today=date(2026, 10, 30), preloaded_places=_places(),
                      search_places=fx.search_places, load_place=fx.load_place)
    _propose(ctx, {"op": "add", "new_place": "Tuileries Garden", "day": 1, "start": "13:45", "minutes": 60})
    [rain] = [c for c in ctx.change_draft.conflicts if c.kind == "rain"]
    assert "usually has about a 60% chance of rain around 13:45" in rain.message
    assert "historical average" in rain.message


def test_rain_is_the_hours_chance_not_the_days_highest() -> None:
    """Hourly points are stored as "HH:00" (app/services/weather.py). Seen live (2026-11-06): read as ISO times only,
    no hour matched, so a visit at 15:00 (3%) was warned with the day's 92%."""
    from recommendation_system.schemas.itinerary import HourlyForecastPoint

    days = fx.days()
    assert days[0].weather is not None
    hourly = [HourlyForecastPoint(time=f"{h:02d}:00", precipitation_likelihood=3.0 if h < 17 else 81.0,
                                  condition="Rain" if h >= 17 else "Cloudy") for h in range(24)]
    days[0] = days[0].model_copy(update={"weather": days[0].weather.model_copy(
        update={"precipitation_likelihood": 92.0, "hourly_forecast": hourly})})

    def rain_after(op: Mapping[str, object]) -> list[str]:
        snap = build_snapshot(fx.trip(), days, dict(fx.latest()))
        ctx = ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(), snapshot=snap,
                          today=date(2026, 10, 30), preloaded_places=_places(),
                          search_places=fx.search_places, load_place=fx.load_place)
        _propose(ctx, op)
        return [c.message for c in ctx.change_draft.conflicts if c.kind == "rain"]

    assert rain_after({"op": "add", "new_place": "Tuileries Garden", "day": 1, "start": "13:45", "minutes": 60}) == []
    [wet] = rain_after({"op": "add", "new_place": "Tuileries Garden", "day": 1, "start": "17:30", "minutes": 60})
    assert "81% chance of rain around 17:30 (rain)" in wet


def test_a_dinner_over_budget_gets_a_cheaper_restaurant_not_a_cafe_or_no_dinner() -> None:
    """Seen live (2026-11-06): a dinner that took the trip over budget was offered a breakfast cafe that was open then
    ("La Desayunería instead of Disfrutar") and the day with no dinner at all ("Without Disfrutar")."""
    star = fx._rec("p_star", "Le Grand Restaurant", "restaurant", (48.8600, 2.3420), 20,  # famous: priced higher
                   opening_hours="Mo-Su 18:00-23:00", score=4.8, estimated_cost_usd=40.0, notability=60,
                   wikidata="Q999")
    cafe = fx._rec("p_cafe_late", "Café du Soir", "cafe", (48.8601, 2.3421), 21,
                   opening_hours="Mo-Su 08:00-22:00", score=4.0, estimated_cost_usd=8.0)
    bistro = fx._rec("p_bistro_cheap", "Bistrot Voisin", "restaurant", (48.8603, 2.3418), 22,
                     opening_hours="Mo-Su 18:00-23:00", score=3.9, estimated_cost_usd=15.0)
    ctx = _ctx(_places(star, cafe, bistro), _with_budget(175))  # the plan costs $149
    out = _propose(ctx, {"op": "add", "new_place": "Le Grand Restaurant", "day": 3, "start": "19:00"})
    assert "budget" in _kinds(ctx)
    assert out["alternatives"], out
    for label in out["alternatives"]:
        assert "Café du Soir" not in label and not label.startswith("Without Le Grand Restaurant"), label
    assert any(label.startswith("Bistrot Voisin instead of Le Grand Restaurant") for label in out["alternatives"])
    _no_blocking(ctx)
