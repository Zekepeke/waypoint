"""The trip's hotel (Story 8): get_hotel reads the hotel the trip page saved, places_near searches around it, and the
Trip section names it, so "what's open near my hotel on day 2?" is answered from real data."""

import asyncio
import json
from collections.abc import Mapping
from typing import Any

from app.schemas.trips import TripOut
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.types import ToolCall
from trip_assistant.prompts.context_block import clear_rendered, render_trip_section
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry

REGISTRY = ToolRegistry(READ_TOOLS)


def _ctx(trip: TripOut) -> ToolContext:
    return ToolContext(trip_id="trip-1", trip=trip, user_id="owner-1",
                       snapshot=build_snapshot(trip, fx.days(), fx.latest()), preloaded_places=fx.recommendations())


def _call(trip: TripOut, name: str, args: Mapping[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), _ctx(trip)))
    assert result.ok, result.content
    return json.loads(result.content)


def test_get_hotel_reads_the_saved_hotel_and_the_other_options() -> None:
    hotel = _call(fx.trip_with_hotel(), "get_hotel", {})
    assert hotel["found"] is True and hotel["name"] == "Hôtel du Louvre"
    assert (hotel["price_per_night_usd"], hotel["total_usd"], hotel["nights"]) == (240, 480, 2)
    assert (hotel["check_in"], hotel["check_out"]) == ("2026-11-02", "2026-11-04")
    assert hotel["address"] == "Place André Malraux" and hotel["stars"] == 4
    assert [o["name"] for o in hotel["other_options"]] == ["Le Petit Hostel"]


def test_without_a_hotel_get_hotel_says_so() -> None:
    assert _call(fx.trip(), "get_hotel", {})["found"] is False
    off = fx.trip_with_hotel()
    off = off.model_copy(update={"preferences": off.preferences.model_copy(update={"suggest_hotels": False})})
    result = _call(off, "get_hotel", {})
    assert result["found"] is False and "turned off" in result["note"]


def test_whats_open_near_my_hotel_on_day_2() -> None:
    result = _call(fx.trip_with_hotel(), "places_near", {"near_hotel": True, "day": 2, "time": "18:30"})
    assert result["near"] == "Hôtel du Louvre (your hotel)"
    assert result["when"] == "Tuesday 2026-11-03 at 18:30"
    names = [p["name"] for p in result["places"]]
    assert "Late Bar" in names and "Tourist Trap Diner" not in names  # open then; never the excluded place
    assert all("distance_km" in p and p["hours_that_day"] for p in result["places"])


def test_near_my_hotel_without_one_says_no_hotel_is_saved() -> None:
    result = _call(fx.trip(), "places_near", {"near_hotel": True, "day": 2})
    assert result["found"] is False and "No hotel is saved" in result["note"]


def test_the_trip_section_names_the_hotel() -> None:
    clear_rendered()
    with_hotel = render_trip_section(build_snapshot(fx.trip_with_hotel(), fx.days(), fx.latest()))
    assert "Hotel: Hôtel du Louvre, Place André Malraux" in with_hotel
    clear_rendered()
    assert "Hotel: none saved" in render_trip_section(build_snapshot(fx.trip(), fx.days(), fx.latest()))
