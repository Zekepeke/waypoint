"""Story 12's tools on a generated Barcelona trip (the fake places client, no network): replan_day plans one stay day
again into the turn's draft, find_events reads Story 10's events (the development fixture here), propose_event pins
one of them into the draft. None of them writes anything; the draft is all they change.

The trip lands on its first day (2026-11-02) at 13:00, as main's flight data has it, and flies home on its last
(2026-11-06, a departure day with no activities).
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Mapping
from datetime import date, datetime, timezone
from functools import lru_cache
from typing import Any
from unittest.mock import MagicMock

import pytest

from app.config import get_settings
from app.schemas.hotels import HotelSearchResponse
from app.services.events import service as events_service
from app.services.trip_costs import live_costs
from recommendation_system import engine
from recommendation_system.api import regenerate_day as regen
from recommendation_system.api import service as plan_service
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import LatLng
from recommendation_system.scheduling.one_day import day_hash
from recommendation_system.scheduling.pinned import minutes
from recommendation_system.schemas.request import FlightTimes
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.integration.test_one_day import REQUEST
from trip_assistant.api.dependencies import get_event_lookup
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.types import ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import make_trip
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write import WRITE_TOOLS

CONFIG = get_recommender_config()
REGISTRY = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)
LANDING = REQUEST.model_copy(update={"flight_times": FlightTimes.model_validate({"arriveAt": "2026-11-02T13:00:00"})})
FIRST, SECOND, LAST = date(2026, 11, 2), date(2026, 11, 3), date(2026, 11, 6)
FIXTURE_EVENT = "Z7r9jZ1A7fxSample1"  # backend/fixtures/ticketmaster_sample.json, 19:30


@lru_cache(maxsize=1)
def _generated() -> engine.GenerationResult:
    return asyncio.run(engine.generate(LANDING, FakePlacesClient(CONFIG), CONFIG,
                                       now=datetime(2026, 10, 1, tzinfo=timezone.utc)))


def _latest() -> dict[str, Any]:
    latest = plan_service._metadata(_generated(), "fingerprint", CONFIG, False, [])
    return {**latest, "status": "complete", "generatedAt": datetime(2026, 10, 1, tzinfo=timezone.utc),
            "request": LANDING.model_dump(by_alias=True, mode="json")}


def _trip(**update: Any) -> Any:
    return make_trip().model_copy(update={"version": 3, "start_date": LANDING.start_date, "end_date": LANDING.end_date,
                                          "pinned_items": [], **update})


@pytest.fixture(autouse=True)
def _trip_settings_unchanged(monkeypatch: pytest.MonkeyPatch) -> None:
    """The trip's settings read as the plan's own (one day can be planned on its own)."""
    monkeypatch.setattr(regen, "trip_json_to_generate_request", lambda data: LANDING)


def _ctx(trip: Any = None) -> ToolContext:
    trip = trip or _trip()
    days = [d.model_copy(deep=True) for d in _generated().days]
    return ToolContext(trip_id=trip.id, trip=trip, user_id="owner-1", db=MagicMock(),
                       snapshot=build_snapshot(trip, days, _latest()), today=date(2026, 10, 30),
                       preloaded_places=[r.model_copy(deep=True) for r in _generated().recommendations])


def _call(ctx: ToolContext, name: str, args: Mapping[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx))
    assert result.ok, result.content
    return json.loads(result.content)


def _drafted(ctx: ToolContext, on: date) -> Any:
    assert ctx.change_draft.days is not None
    return next(d for d in ctx.change_draft.days if d.date == on)


def _with_fixture_events(ctx: ToolContext, monkeypatch: pytest.MonkeyPatch) -> None:
    """The route's event lookup (api/dependencies.get_event_lookup), on the development fixture: no key, asked for."""
    monkeypatch.setattr(events_service, "day_location", lambda db, trip_id, when: LatLng(41.3874, 2.1686))
    settings = get_settings().model_copy(update={"ticketmaster_api_key": "", "events_fixture": True})
    ctx.find_events = get_event_lookup(trip=ctx.trip, db=MagicMock(), settings=settings)


# ---- replan_day ----

def test_replanning_the_landing_day_starts_after_the_flight_lands() -> None:
    """Main's flight data: landing at 13:00 leaves the day from 13:00 plus the way from the airport (arrivals())."""
    ctx = _ctx()
    out = _call(ctx, "replan_day", {"day": 1})
    assert out["ok"] is True and out["date"] == FIRST.isoformat()
    day = _drafted(ctx, FIRST)
    assert day.activities
    assert min(minutes(a.start_time) for a in day.activities) >= minutes("13:00") + CONFIG.day.arrival_buffer_min
    replaced = ctx.change_draft.replaced[FIRST]
    assert replaced.day == day and replaced.hash == day_hash(day)  # saved on Apply as planned, with its hash


def test_a_travel_day_is_refused_in_words() -> None:
    ctx = _ctx()
    out = _call(ctx, "replan_day", {"on_date": LAST.isoformat()})
    assert out["ok"] is False and "travel days and the way home" in out["problems"][0]
    assert ctx.change_draft.is_empty


@pytest.mark.parametrize("args, says", [
    ({"on_date": "2026-12-25"}, "Dec 25 isn't one of this trip's days (Nov 2 to Nov 6)"),
    ({"day": 9}, "This trip has no day 9: it has 5 days"),
    ({}, "Say which day"),
])
def test_a_day_outside_the_trip_is_refused_in_words(args: dict[str, object], says: str) -> None:
    ctx = _ctx()
    out = _call(ctx, "replan_day", args)
    assert out["ok"] is False and says in out["problems"][0]
    assert ctx.change_draft.is_empty


def test_an_unknown_thing_to_avoid_is_refused_in_words() -> None:
    out = _call(_ctx(), "replan_day", {"day": 2, "avoid": ["Sagrada Unicorn"]})
    assert out["ok"] is False and "'Sagrada Unicorn' isn't one of this trip's places" in out["problems"][0]


def test_replanning_writes_nothing_and_keeps_everything_else() -> None:
    ctx = _ctx()
    stored = [d.model_dump() for d in ctx.snapshot.days]  # type: ignore[union-attr]
    out = _call(ctx, "replan_day", {"day": 2, "pace": "relaxed", "indoor_only": True})
    assert out["ok"] is True and "Plan day 2 again (relaxed, indoors)" in out["change_log"]
    assert ctx.db.mock_calls == []  # type: ignore[union-attr]
    assert [d.model_dump() for d in ctx.snapshot.days] == stored  # type: ignore[union-attr]
    assert ctx.trip.pinned_items == []
    others = [d for d in ctx.change_draft.days or () if d.date != SECOND]
    assert [d.model_dump() for d in others] == [d for d in stored if d["date"] != SECOND]
    # Small result for the free tier: the day's stops as one line each.
    assert all(isinstance(s, str) for s in out["stops"]) and len(json.dumps(out)) < 2000


def test_lodging_cost_is_the_same_after_a_replan() -> None:
    """Lodging is the trip's hotel (trip.hotelOptions, priced per room) and the plan's budget record; a replanned
    day touches neither."""
    hotel = HotelSearchResponse(has_hotels=True, destination="Barcelona", check_in_date="2026-11-02",
                                check_out_date="2026-11-06", nights=4, hotel=fx.HOTEL, options=[fx.HOTEL],
                                provider="booking.com")
    trip = _trip(hotel_options=hotel)
    ctx = _ctx(trip)
    before = plan_service.current_budget(_latest(), list(ctx.snapshot.days), live_costs(trip))  # type: ignore[union-attr]
    _call(ctx, "replan_day", {"day": 3})
    after = plan_service.current_budget(_latest(), list(ctx.change_draft.days or ()), live_costs(trip))
    assert before.lodging_usd is not None and before.lodging_included
    assert (after.lodging_usd, after.lodging_group_usd, after.lodging_room_usd) == (
        before.lodging_usd, before.lodging_group_usd, before.lodging_room_usd)
    assert ctx.trip.hotel_options == hotel


def test_a_later_edit_acts_on_the_replanned_day() -> None:
    ctx = _ctx()
    _call(ctx, "replan_day", {"day": 2})
    first = next(a for a in _drafted(ctx, SECOND).activities if a.place_id and not a.is_meal)
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": first.place_id}]})
    assert out["ok"] is True, out
    day = _drafted(ctx, SECOND)
    assert first.place_id not in {a.place_id for a in day.activities}
    assert ctx.change_draft.replaced[SECOND].day == day  # the edited day is what Apply saves for that date


# ---- find_events and propose_event ----

def test_find_events_uses_the_fixture_and_remembers_what_it_returned(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    out = _call(ctx, "find_events", {"day": 2})
    assert out["found"] is True and out["date"] == SECOND.isoformat() and "sample events" in out["note"]
    ids = [e["id"] for e in out["events"]]
    assert FIXTURE_EVENT in ids and set(ids) == set(ctx.events_seen)
    assert set(out["events"][0]) == {"id", "name", "time", "venue", "kind"}  # small


def test_find_events_without_a_provider_says_so() -> None:
    ctx = _ctx()
    out = _call(ctx, "find_events", {"day": 2})
    assert out["found"] is False and "aren't available" in out["note"]


def test_propose_event_pins_it_into_the_draft_and_writes_nothing(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    _call(ctx, "find_events", {"day": 2})
    out = _call(ctx, "propose_event", {"event_id": FIXTURE_EVENT})
    assert out["ok"] is True and out["time"] == "19:30-22:00", out
    [item] = ctx.change_draft.pin_items
    assert item.source_ref is not None and item.source_ref.id == FIXTURE_EVENT and item.date == SECOND
    stop = next(a for a in _drafted(ctx, SECOND).activities if a.source == "pinned")
    assert stop.pinned_id == item.id and (stop.start_time, stop.end_time) == ("19:30", "22:00")
    assert ctx.trip.pinned_items == [] and ctx.db.mock_calls == []  # type: ignore[union-attr]


def test_propose_event_refuses_an_event_not_returned_this_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_event", {"event_id": FIXTURE_EVENT})  # never looked up
    assert out["ok"] is False and "isn't an event find_events returned this turn" in out["problems"][0]
    assert ctx.change_draft.is_empty and not ctx.change_draft.pin_items


def test_the_same_event_twice_is_refused(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    _call(ctx, "find_events", {"day": 2})
    _call(ctx, "propose_event", {"event_id": FIXTURE_EVENT})
    out = _call(ctx, "propose_event", {"event_id": FIXTURE_EVENT})
    assert out["ok"] is False and "already pinned" in out["problems"][0]


# ---- several steps in one message ----

def test_one_round_of_edits_lands_every_step_in_one_draft(monkeypatch: pytest.MonkeyPatch) -> None:
    """The model calls several edit tools in one round (they run concurrently); the draft lock keeps each step built
    on the last, so the proposal has all of them."""
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    _call(ctx, "find_events", {"day": 2})

    async def slow_forecasts(self: ToolContext) -> dict[date, Any]:
        await asyncio.sleep(0)  # a real lookup suspends here, letting the other calls in the round run
        return {}

    monkeypatch.setattr(ToolContext, "forecasts", slow_forecasts)

    async def round_() -> list[Any]:
        calls = [ToolCall("a", "replan_day", json.dumps({"day": 3, "indoor_only": True})),
                 ToolCall("b", "propose_event", json.dumps({"event_id": FIXTURE_EVENT})),
                 ToolCall("c", "replan_day", json.dumps({"day": 4, "pace": "relaxed"}))]
        return list(await asyncio.gather(*(REGISTRY.dispatch(c, ctx) for c in calls)))

    results = asyncio.run(round_())
    assert all(json.loads(r.content)["ok"] for r in results), [r.content for r in results]
    draft = ctx.change_draft
    # Every day a planner put together this turn (two replanned, the event's) is saved as previewed.
    assert len(draft.summary) == 3 and set(draft.replaced) == {SECOND, date(2026, 11, 4), date(2026, 11, 5)}
    assert [step.tool for step in draft.steps] == ["replan_day", "propose_event", "replan_day"]
    assert any(a.source == "pinned" for a in _drafted(ctx, SECOND).activities)


def test_replanning_a_day_keeps_an_event_pinned_on_it_this_turn(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    _call(ctx, "find_events", {"day": 2})
    _call(ctx, "propose_event", {"event_id": FIXTURE_EVENT})
    out = _call(ctx, "replan_day", {"day": 2})
    assert out["ok"] is True, out
    pinned = [a for a in _drafted(ctx, SECOND).activities if a.source == "pinned"]
    assert [(a.pinned_id, a.start_time) for a in pinned] == [(ctx.change_draft.pin_items[0].id, "19:30")]
