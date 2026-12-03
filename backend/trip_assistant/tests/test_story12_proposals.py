"""Story 12 end to end without HTTP: a scripted model drives a real turn (agent/loop.py) with the proposal check
(changes/validate.py); the turn's draft becomes one change set (changes/service.new_change_set), applied and undone
through the change store's transaction (the in-memory store here; Firestore in test_firestore_changes.py).

The trip is the generated Barcelona one from test_story12_tools.py: Mon 2026-11-02 (lands 13:00) to Fri 2026-11-06.
"""

from __future__ import annotations

import asyncio
import json
from datetime import date
from typing import Any, Optional, Sequence

import pytest

from app.errors import ChangeStale
from app.schemas.hotels import HotelSearchResponse
from app.schemas.pinned_items import PinnedItem, PinnedSourceRef, PinnedVenue
from recommendation_system.schemas import Activity, Day
from recommendation_system.schemas.common import LatLngOut
from trip_assistant.agent.events import AnswerReset, ToolFinished, ToolStarted
from trip_assistant.api.schemas import ChangeSetOut
from trip_assistant.agent.loop import MAX_EDIT_TOOL_ROUNDS, TurnCompleted, TurnResult, run_turn
from trip_assistant.changes.draft import ChangeDraft, Step
from trip_assistant.changes.models import ChangeSet
from trip_assistant.changes.proposal import CHANGED
from trip_assistant.changes.repository import InMemoryChangeStore
from trip_assistant.changes.service import apply_decision, new_change_set, touched_places, undo_decision
from trip_assistant.changes.validate import CHECK_LABEL, CHECK_TOOL, ProposalCheck, mentioned_dates
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.fake import ScriptedLLMClient, reply, tool_calls
from trip_assistant.llm.types import ChatMessage, LLMToolCallRejected, LLMUnavailable, ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.test_story12_tools import (  # noqa: F401 (the autouse fixture applies here too)
    CONFIG,
    FIXTURE_EVENT,
    REGISTRY,
    SECOND,
    _ctx,
    _generated,
    _latest,
    _trip,
    _trip_settings_unchanged,
    _with_fixture_events,
)
from trip_assistant.tools.registry import ToolContext

UID = "owner-1"
THIRD, FOURTH = date(2026, 11, 4), date(2026, 11, 5)
HOTEL = HotelSearchResponse(has_hotels=True, destination="Barcelona", check_in_date="2026-11-02",
                            check_out_date="2026-11-06", nights=4, hotel=fx.HOTEL, options=[fx.HOTEL],
                            provider="booking.com")


def _turn(ctx: ToolContext, question: str, scripts: list[Any]) -> tuple[list[Any], TurnResult, ScriptedLLMClient]:
    llm = ScriptedLLMClient(scripts=list(scripts))

    async def collect() -> list[Any]:
        return [event async for event in run_turn(
            llm=llm, registry=REGISTRY, ctx=ctx, prompt=[ChatMessage(role="user", content=question)],
            question=question, conversation_id="c1", max_tool_rounds=MAX_EDIT_TOOL_ROUNDS, deadline_s=60,
            proposal_check=ProposalCheck(REGISTRY, question))]

    events = asyncio.run(collect())
    done = next(e for e in events if isinstance(e, TurnCompleted))
    return events, done.result, llm


def _checks(events: Sequence[Any]) -> list[bool]:
    """Each proposal check the checklist shows, and whether it found the proposal clean."""
    started = [e for e in events if isinstance(e, ToolStarted) and e.name == CHECK_TOOL]
    assert all(e.label == CHECK_LABEL for e in started)
    return [e.ok for e in events if isinstance(e, ToolFinished) and e.name == CHECK_TOOL]


def _store(trip: Any) -> InMemoryChangeStore:
    store = InMemoryChangeStore()
    store.seed(trip, [d.model_copy(deep=True) for d in _generated().days], _latest(),
               [r.model_copy(deep=True) for r in _generated().recommendations])
    return store


def _proposed(ctx: ToolContext, store: InMemoryChangeStore) -> ChangeSet:
    assert ctx.snapshot is not None and not ctx.change_draft.is_empty
    change = new_change_set(ctx.change_draft, ctx.snapshot, "c1", UID)
    store.create(change)
    return change


def _apply(store: InMemoryChangeStore, change: ChangeSet) -> ChangeSet:
    return store.transact(change.trip_id, change.id, apply_decision(UID, CONFIG), rec_ids=touched_places)


def _undo(store: InMemoryChangeStore, change: ChangeSet) -> ChangeSet:
    return store.transact(change.trip_id, change.id, undo_decision(UID), rec_ids=touched_places)


def _statuses(store: InMemoryChangeStore, trip_id: str) -> dict[str, tuple[str, Optional[date]]]:
    return {pid: (r.status, r.scheduled_date) for pid, r in store.recs[trip_id].items()}


def _trip_fields(store: InMemoryChangeStore, trip_id: str) -> dict[str, Any]:
    """The trip as stored, without what any edit writes (its version and who/when) and its pinned items."""
    doc = store.trips[trip_id].model_dump()
    return {k: v for k, v in doc.items() if k not in ("version", "updated_at", "updated_by", "pinned_items")}


TWO_STEPS = "Redo day 3 and add the symphony on Tuesday"


def _two_step_turn(monkeypatch: pytest.MonkeyPatch, trip: Any) -> tuple[ToolContext, list[Any], TurnResult]:
    ctx = _ctx(trip)
    _with_fixture_events(ctx, monkeypatch)
    events, result, _ = _turn(ctx, TWO_STEPS, [
        tool_calls(("find_events", '{"day": 2}')),
        tool_calls(("replan_day", '{"day": 3}'), ("propose_event", json.dumps({"event_id": FIXTURE_EVENT}))),
        reply("I'd redo day 3 and add the symphony on day 2."),
    ])
    return ctx, events, result


# ---- one message, one proposal, applied together and undone exactly ----

def test_a_two_step_message_is_one_checked_change_set_with_both(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, events, result = _two_step_turn(monkeypatch, _trip())
    assert _checks(events) == [True]
    change = new_change_set(ctx.change_draft, ctx.snapshot, "c1", UID)  # type: ignore[arg-type]
    assert change.summary == ["Plan day 3 again", "Add Evening Symphony: Dvořák & Brahms on day 2 at 19:30"]
    assert {d.date for d in change.replace_days or []} == {SECOND, THIRD}
    assert [p.source_ref.id for p in change.pin_items if p.source_ref] == [FIXTURE_EVENT]
    assert {d.date for d in change.preview.days} == {SECOND, THIRD}
    assert "couldn't include" not in result.answer


def test_apply_writes_both_as_previewed_and_undo_restores_the_exact_trip(monkeypatch: pytest.MonkeyPatch) -> None:
    trip = _trip(hotel_options=HOTEL)
    ctx, _, _ = _two_step_turn(monkeypatch, trip)
    store = _store(trip)
    days_before = [d.model_dump() for d in store.plan(trip.id)]
    statuses_before = _statuses(store, trip.id)
    trip_before = _trip_fields(store, trip.id)
    change = _proposed(ctx, store)

    applied = _apply(store, change)
    assert applied.status == "applied" and store.trips[trip.id].version == trip.version + 1
    # Applied days are the previewed days: the whole plan as the turn's draft had it.
    assert [d.model_dump() for d in store.plan(trip.id)] == [d.model_dump() for d in ctx.change_draft.days or ()]
    [pin] = store.trips[trip.id].pinned_items
    assert pin.source_ref is not None and pin.source_ref.id == FIXTURE_EVENT
    # Places follow the plan: the new day's and day 2's are scheduled; what the event and the new day pushed out
    # went back to the suggestions.
    planned = {a.place_id: d.date for d in store.plan(trip.id) for a in d.activities if a.place_id}
    pushed_out = {pid for pid, (status, _) in statuses_before.items() if status == "scheduled"} - set(planned)
    assert pushed_out
    assert all(store.recs[trip.id][pid].status == "suggested" for pid in pushed_out)
    assert all(store.recs[trip.id][pid].scheduled_date == on for pid, on in planned.items() if pid in store.recs[trip.id])
    assert _trip_fields(store, trip.id) == trip_before  # lodging and every other trip field untouched

    undone = _undo(store, applied)
    assert undone.status == "undone"
    assert [d.model_dump() for d in store.plan(trip.id)] == days_before
    assert _statuses(store, trip.id) == statuses_before  # the pushed-out suggestions are back on their days
    assert store.trips[trip.id].pinned_items == []
    assert _trip_fields(store, trip.id) == trip_before


def test_apply_is_refused_when_the_trip_changed_after_the_proposal(monkeypatch: pytest.MonkeyPatch) -> None:
    trip = _trip()
    ctx, _, _ = _two_step_turn(monkeypatch, trip)
    store = _store(trip)
    change = _proposed(ctx, store)
    days_before = [d.model_dump() for d in store.plan(trip.id)]
    store.update_trip(trip.id, {"name": "Renamed by a friend"})  # any edit bumps the version

    with pytest.raises(ChangeStale):
        _apply(store, change)
    assert [d.model_dump() for d in store.plan(trip.id)] == days_before and store.trips[trip.id].pinned_items == []
    assert store.get(trip.id, change.id).status == "pending"  # type: ignore[union-attr]


def test_undo_is_refused_when_the_trip_changed_after_apply(monkeypatch: pytest.MonkeyPatch) -> None:
    trip = _trip()
    ctx, _, _ = _two_step_turn(monkeypatch, trip)
    store = _store(trip)
    applied = _apply(store, _proposed(ctx, store))
    store.update_trip(trip.id, {"name": "Renamed by a friend"})
    with pytest.raises(ChangeStale):
        _undo(store, applied)


def test_a_previewed_day_that_no_longer_matches_its_hash_is_not_applied(monkeypatch: pytest.MonkeyPatch) -> None:
    trip = _trip()
    ctx, _, _ = _two_step_turn(monkeypatch, trip)
    store = _store(trip)
    change = _proposed(ctx, store)
    assert change.replace_days
    tampered = change.replace_days[0].model_copy(update={"activities": change.replace_days[0].activities[1:]})
    store.changes[(trip.id, change.id)] = change.model_copy(update={"replace_days": [tampered, *change.replace_days[1:]]})
    with pytest.raises(ChangeStale) as refused:
        _apply(store, change)
    assert refused.value.message == CHANGED


# ---- the repair round ----

def test_a_day_the_traveler_didnt_mention_is_sent_back_and_fixed() -> None:
    ctx = _ctx()
    events, result, llm = _turn(ctx, "Redo day 3", [
        tool_calls(("replan_day", '{"day": 4}')),
        reply("I'd redo day 4."),
        tool_calls(("replan_day", '{"day": 3}')),
        reply("I'd redo day 3."),
    ])
    repair = llm.calls[2].messages[-1].content or ""
    assert "- Plan day 4 again: it also changes Thu Nov 5, which you didn't ask to change" in repair
    assert len(repair) < 600  # small: the free tier's tokens
    assert any(isinstance(e, AnswerReset) for e in events)
    assert _checks(events) == [False, True]
    assert set(ctx.change_draft.replaced) == {THIRD} and ctx.change_draft.summary == ["Plan day 3 again"]
    assert result.answer == "I'd redo day 3."


def test_a_repair_the_model_doesnt_make_leaves_out_only_the_bad_step_and_says_so() -> None:
    ctx = _ctx()
    events, result, _ = _turn(ctx, "Redo day 3", [
        tool_calls(("replan_day", '{"day": 3}'), ("replan_day", '{"day": 4}')),
        reply("I'd redo days 3 and 4."),
        reply("I'd redo day 3."),
    ])
    assert _checks(events) == [False]
    assert ctx.change_draft.summary == ["Plan day 3 again"] and set(ctx.change_draft.replaced) == {THIRD}
    assert result.answer.endswith("I couldn't include Plan day 4 again (it also changes Thu Nov 5, which you didn't "
                                  "ask to change).")


def test_a_repair_that_is_still_wrong_is_left_out_and_nothing_invalid_is_proposed() -> None:
    ctx = _ctx()
    events, result, _ = _turn(ctx, "Redo day 3", [
        tool_calls(("replan_day", '{"day": 4}')),
        reply("I'd redo day 4."),
        tool_calls(("replan_day", '{"day": 4, "pace": "relaxed"}')),
        reply("I'd redo day 4 at a relaxed pace."),
    ])
    assert _checks(events) == [False, False]
    assert ctx.change_draft.is_empty  # no change set is saved or streamed
    assert "I couldn't include Plan day 4 again (relaxed) (it also changes Thu Nov 5" in result.answer


# ---- each rule (on the fixture Paris trip: day 1 Mon Nov 2 has the Louvre, a must-visit, 09:00-11:30) ----

def _paris(question: str, days: list[Day], steps: list[Step], *, pins: Sequence[PinnedItem] = (),
           trip: Any = None, before: Optional[list[Day]] = None) -> list[str]:
    trip = trip or fx.trip()
    ctx = ToolContext(trip_id="trip-1", trip=trip, user_id=UID, snapshot=build_snapshot(trip, before or fx.days(),
                      fx.latest()), today=date(2026, 10, 30), preloaded_places=fx.recommendations())
    ctx.change_draft = ChangeDraft(days=tuple(days), steps=steps, pin_items=list(pins), summary=[
        line for step in steps for line in step.lines])
    return [issue.reason for issue in asyncio.run(ProposalCheck(REGISTRY, question).issues(ctx))]


def _with(day_index: int, activities: list[Activity], days: Optional[list[Day]] = None) -> list[Day]:
    days = [d.model_copy(deep=True) for d in (days or fx.days())]
    days[day_index] = days[day_index].model_copy(update={"activities": activities})
    return days


def _step(on: Sequence[date], args: str = "{}", tool: str = "propose_plan_change") -> Step:
    return Step(tool, args, ("A change",), frozenset(on))


def _stop(place_id: Optional[str], name: str, start: str, end: str, **extra: Any) -> Activity:
    return Activity(place_id=place_id, name=name, category=extra.pop("category", "museum"), start_time=start,
                    end_time=end, location=LatLngOut(lat=48.86, lng=2.34), **extra)


MON, TUE, WED = fx.MONDAY, date(2026, 11, 3), date(2026, 11, 4)


def test_reading_the_days_a_message_names() -> None:
    days = fx.days()  # Mon Nov 2, Tue Nov 3, Wed Nov 4
    assert mentioned_dates("Redo day 2", days) == {TUE}
    assert mentioned_dates("days 1 and 3", days) == {MON, WED}
    assert mentioned_dates("days 1-3", days) == {MON, TUE, WED}
    assert mentioned_dates("something indoors on Tuesday", days) == {TUE}
    assert mentioned_dates("Nov 4 please", days) == {WED}
    assert mentioned_dates("on the 2nd of November", days) == {MON}
    assert mentioned_dates("11/3 and 2026-11-04", days) == {TUE, WED}
    assert mentioned_dates("lighter first day, busier last day", days) == {MON, WED}
    assert mentioned_dates("make it more relaxed", days) == set()


def test_rule_days_not_mentioned() -> None:
    rodin_gone = _with(2, [])
    assert _paris("Lighten day 1", rodin_gone, [_step([WED], '{"ops":[{"op":"remove","stop":"Rodin"}]}')]) == [
        "it also changes Wed Nov 4, which you didn't ask to change"]
    # Naming the stop names its day; with no day in the message, the days the step itself named are the limit.
    assert _paris("Drop the Rodin museum", rodin_gone, [_step([WED], '{"ops":[{"op":"remove","stop":"Rodin"}]}')]) == []
    assert _paris("Make it lighter", rodin_gone, [_step([WED], '{"ops":[{"op":"remove","stop":"Musée Rodin"}]}')]) == []
    assert _paris("Make it lighter", rodin_gone, [_step([WED], '{"ops":[{"op":"remove","stop":"Eiffel Tower"}]}')]) == [
        "it also changes Wed Nov 4, which you didn't ask to change"]


def test_rule_must_visits_and_own_stops_keep_their_times() -> None:
    day1 = fx.days()[0].activities
    louvre_later = [day1[0].model_copy(update={"start_time": "10:30", "end_time": "12:30"}), *day1[1:]]
    assert _paris("Add a cafe on day 1", _with(0, louvre_later), [_step([MON])]) == [
        "your must-visit Louvre Museum would be moved to 10:30 on Mon Nov 2"]
    # Unless the traveler's step names it.
    assert _paris("Move the Louvre on day 1 to 10:30", _with(0, louvre_later),
                  [_step([MON], '{"ops":[{"op":"retime","stop":"Louvre","start":"10:30"}]}')]) == []
    own = _with(1, [*fx.days()[1].activities, _stop(None, "Picnic with friends", "15:00", "16:00", source="user")])
    assert _paris("Lighter day 2", fx.days(), [_step([TUE])], before=own) == [
        "your own stop Picnic with friends would be dropped"]


def test_rule_pinned_items_stay_and_new_pins_keep_their_time() -> None:
    pinned = _stop(None, "Jazz night", "21:00", "23:00", source="pinned", pinned_id="pin-1", category="event")
    with_pin = _with(1, [*fx.days()[1].activities, pinned])
    assert _paris("Redo day 2", fx.days(), [_step([TUE])], before=with_pin) == [
        "your pinned item Jazz night would be dropped"]
    item = PinnedItem(id="pin-2", title="Opera", date=TUE, start_time="20:30", end_time="23:00",
                      venue=PinnedVenue(name="Opera House", lat=48.87, lng=2.33), added_by=UID,
                      added_at=fx.trip().created_at, source_ref=PinnedSourceRef(provider="ticketmaster", id="ev-1"))
    moved = _stop(None, "Opera", "21:00", "23:00", source="pinned", pinned_id="pin-2", category="event")
    reasons = _paris("Opera on day 2", _with(1, [*fx.days()[1].activities, moved]), [_step([TUE])], pins=[item])
    assert "Opera wouldn't be at its time" in reasons


def test_rule_no_overlaps_and_a_booking_over_a_planned_meal_says_how_to_fix_it() -> None:
    day2 = fx.days()[1].activities  # Eiffel Tower 10:00-12:00, Dinner Place 19:00-20:15
    clash = [day2[0], _stop("p_sainte", "Sainte-Chapelle", "11:00", "12:30"), day2[1]]
    assert _paris("Add Sainte-Chapelle on day 2", _with(1, clash), [_step([TUE])]) == [
        "Eiffel Tower (10:00-12:00) and Sainte-Chapelle (11:00-12:30) overlap on Tue Nov 3"]
    booked = [*day2, _stop("p_sainte", "Sainte-Chapelle", "19:30", "21:00", category="restaurant")]
    ctx_steps = [_step([TUE])]
    trip = fx.trip()
    ctx = ToolContext(trip_id="trip-1", trip=trip, user_id=UID, snapshot=build_snapshot(trip, fx.days(), fx.latest()),
                      preloaded_places=fx.recommendations())
    ctx.change_draft = ChangeDraft(days=tuple(_with(1, booked)), steps=ctx_steps, summary=["A change"],
                                   booked={"p_sainte"})
    [issue] = asyncio.run(ProposalCheck(REGISTRY, "Dinner booking on day 2").issues(ctx))
    assert issue.reason == ("booked Sainte-Chapelle at 19:30 overlaps the planned meal Dinner Place (19:00-20:15); "
                            "remove or move the planned meal")


def test_rule_every_stop_has_a_source() -> None:
    made_up = [*fx.days()[2].activities, _stop("osm_invented", "Le Restaurant Imaginaire", "13:00", "14:00")]
    assert _paris("Lunch on day 3", _with(2, made_up), [_step([WED])]) == [
        "Le Restaurant Imaginaire isn't one of the trip's places or events"]
    item = PinnedItem(id="pin-3", title="Unknown gig", date=WED, start_time="20:00", end_time="22:00",
                      venue=PinnedVenue(name="Somewhere", lat=48.87, lng=2.33), added_by=UID,
                      added_at=fx.trip().created_at, source_ref=PinnedSourceRef(provider="ticketmaster", id="not-seen"))
    gig = _stop(None, "Unknown gig", "20:00", "22:00", source="pinned", pinned_id="pin-3", category="event")
    assert _paris("A concert on day 3", _with(2, [*fx.days()[2].activities, gig]), [_step([WED])], pins=[item]) == [
        "Unknown gig isn't one of the trip's places or events"]


# ---- what the card and the checklist get (Phase 3) ----

def test_the_card_gets_one_line_per_change_and_the_checklist_names_days(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx, events, _ = _two_step_turn(monkeypatch, _trip())
    labels = [e.label for e in events if isinstance(e, ToolStarted)]
    assert labels == ["Finding events Tuesday", "Replanning Wednesday",
                      "Adding Evening Symphony: Dvořák & Brahms", CHECK_LABEL]
    change = new_change_set(ctx.change_draft, ctx.snapshot, "c1", UID)  # type: ignore[arg-type]
    replan, event = change.lines
    assert (replan.kind, replan.day_number, replan.on_date, replan.pace, replan.indoor_only) == (
        "replan", 3, THIRD, "default", False)
    assert "regenerated" in [r.code for r in replan.reasons]  # Story 11's reason, worded by the page
    assert event.kind == "event" and event.event is not None
    assert (event.event.start, event.event.end, event.event.venue, event.event.sample) == (
        "19:30", "22:00", "Symphony Hall", True)  # the development fixture: marked Sample
    # Each visit says where it came from, so the card can mark the kept ones.
    assert all(v.source for d in change.preview.days for v in d.after)
    assert any(v.source == "pinned" for d in change.preview.days for v in d.after)
    out = json.loads(ChangeSetOut.of(change).model_dump_json(by_alias=True))
    assert out["lines"][1]["event"]["sample"] is True and out["lines"][0]["onDate"] == THIRD.isoformat()
    assert out["leftOut"] == []


def test_replanning_with_settings_is_labelled_with_them() -> None:
    ctx = _ctx()
    call = ToolCall("c", "replan_day", '{"day": 5, "pace": "relaxed", "indoor_only": true}')
    assert REGISTRY.label(call, ctx) == "Replanning Friday: relaxed, indoor only"
    assert REGISTRY.label(ToolCall("c", "replan_day", '{"day": 9}'), ctx) == "Replanning day 9"


def test_what_the_check_left_out_goes_on_the_card_too() -> None:
    ctx = _ctx()
    _turn(ctx, "Redo day 3", [
        tool_calls(("replan_day", '{"day": 3}'), ("replan_day", '{"day": 4}')),
        reply("I'd redo days 3 and 4."),
        reply("I'd redo day 3."),
    ])
    change = new_change_set(ctx.change_draft, ctx.snapshot, "c1", UID)  # type: ignore[arg-type]
    assert change.left_out == ["Plan day 4 again (it also changes Thu Nov 5, which you didn't ask to change)"]
    assert [line.text for line in change.lines] == ["Plan day 3 again"]


# ---- Phase 4 fixes: adding an event by asking, the last round, bookings over meals and at the time asked ----

def test_find_events_without_add_says_how_to_add_one(monkeypatch: pytest.MonkeyPatch) -> None:
    from trip_assistant.tools.read.events import NEXT_PICK

    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    out = _run_tool(ctx, "find_events", {"day": 2})
    assert out["next"] == NEXT_PICK and ctx.change_draft.is_empty


def test_find_events_with_add_pins_the_first_that_fits_the_time_of_day(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    out = _run_tool(ctx, "find_events", {"day": 2, "add": True, "time_of_day": "night"})
    assert out["added"]["ok"] is True, out
    [item] = ctx.change_draft.pin_items
    assert (item.title, item.start_time) == ("Evening Symphony: Dvořák & Brahms", "19:30")  # first from 19:00 on
    assert [s.tool for s in ctx.change_draft.steps] == ["propose_event"]  # left out and rebuilt like propose_event
    assert REGISTRY.label(ToolCall("c", "find_events", '{"day": 2, "add": true, "time_of_day": "night"}'), ctx) == (
        "Finding events Tuesday night to add one")


def test_find_events_with_add_says_why_nothing_was_added(monkeypatch: pytest.MonkeyPatch) -> None:
    ctx = _ctx()
    _with_fixture_events(ctx, monkeypatch)
    viewer = ToolContext(**{**ctx.__dict__, "can_edit": False})
    assert _run_tool(viewer, "find_events", {"day": 2, "add": True})["added"]["ok"] is False
    assert viewer.change_draft.is_empty
    early = _run_tool(ctx, "find_events", {"day": 2, "add": True, "time_of_day": "morning"})
    assert early["added"]["ok"] is True and ctx.change_draft.pin_items[0].start_time == "11:00"


def test_an_edit_turn_has_five_rounds_and_the_last_call_offers_no_tools() -> None:
    ctx = _ctx()
    rounds = [tool_calls(("get_day", f'{{"day": {n}}}')) for n in (1, 2, 3, 4, 5)]
    _, _, llm = _turn(ctx, "What's on each day?", [*rounds, reply("Here's each day.")])
    assert MAX_EDIT_TOOL_ROUNDS == 5
    assert [bool(call.tools) for call in llm.calls] == [True] * 5 + [False]


@pytest.mark.parametrize("refusal", [LLMUnavailable("Tool choice is none, but model called a tool"),
                                     LLMToolCallRejected("tool_use_failed")])
def test_a_tool_call_on_the_last_round_ends_the_turn_with_the_draft(refusal: Exception) -> None:
    ctx = _ctx()
    rounds = [tool_calls(("replan_day", '{"day": 3}'))] + [
        tool_calls(("get_day", f'{{"day": {n}}}')) for n in (1, 2, 3, 4)]
    events, result, _ = _turn(ctx, "Redo Wednesday", [*rounds, refusal])
    assert result.answer.startswith("I've drafted this change: Plan day 3 again.")
    assert ctx.change_draft.summary == ["Plan day 3 again"] and _checks(events) == [True]


def test_a_booking_takes_the_place_of_the_planned_meal_it_overlaps() -> None:
    from trip_assistant.tests.test_write_tools import _ctx as paris_ctx

    def paris() -> ToolContext:
        ctx = paris_ctx()
        ctx.search_places, ctx.load_place = fx.search_places, fx.load_place  # Septime isn't in the trip's data
        return ctx

    ctx = paris()
    out = _run_tool(ctx, "propose_plan_change", {"ops": [{"op": "book", "new_place": "Septime", "day": 2,
                                                          "start": "19:30", "end": "21:15"}]})
    assert out["change_log"] == ["Book Septime on day 2, 19:30-21:15 instead of Dinner Place"]
    # Not the traveler's own dinner (nor a pinned item or a must-visit): that stays, and the overlap is the
    # proposal check's to catch.
    ctx = paris()
    assert ctx.snapshot is not None
    days = [d.model_copy(deep=True) for d in ctx.snapshot.days]
    days[1].activities[1] = days[1].activities[1].model_copy(update={"source": "user"})
    ctx.snapshot = build_snapshot(ctx.trip, days, fx.latest())
    out = _run_tool(ctx, "propose_plan_change", {"ops": [{"op": "book", "new_place": "Septime", "day": 2,
                                                          "start": "19:30", "end": "21:15"}]})
    assert out["change_log"] == ["Book Septime on day 2, 19:30-21:15"]


def test_reading_times_from_a_message() -> None:
    from trip_assistant.changes.validate import mentioned_times

    assert mentioned_times("Book dinner at Roscioli at 7:30 on day 2") == {"07:30", "19:30"}
    assert mentioned_times("8pm on Friday") == {"20:00"}
    assert mentioned_times("a 9am tour and lunch at 13:15") == {"09:00", "13:15"}
    assert mentioned_times("days 2 and 3") == set()


def test_rule_a_booking_is_at_the_time_asked_for() -> None:
    booking = '{"ops":[{"op":"book","new_place":"Sainte-Chapelle","day":2,"start":"18:30"}]}'
    day2 = fx.days()[1].activities
    booked = [day2[0], _stop("p_sainte", "Sainte-Chapelle", "18:30", "19:00")]
    trip = fx.trip()
    ctx = ToolContext(trip_id="trip-1", trip=trip, user_id=UID, snapshot=build_snapshot(trip, fx.days(), fx.latest()),
                      preloaded_places=fx.recommendations())
    ctx.change_draft = ChangeDraft(days=tuple(_with(1, booked)), steps=[_step([TUE], booking)], summary=["Book"],
                                   booked={"p_sainte"})
    issues = asyncio.run(ProposalCheck(REGISTRY, "Book Sainte-Chapelle at 7:30 on day 2").issues(ctx))
    assert [i.reason for i in issues] == ["the booking is at 18:30, not the time you gave"]
    # A later step that moved it: the booking isn't at its time any more.
    moved = [day2[0], _stop("p_sainte", "Sainte-Chapelle", "20:00", "20:30")]
    ctx.change_draft = ChangeDraft(days=tuple(_with(1, moved)), steps=[_step([TUE], booking)], summary=["Book"],
                                   booked={"p_sainte"})
    issues = asyncio.run(ProposalCheck(REGISTRY, "Book Sainte-Chapelle on day 2").issues(ctx))
    assert [i.reason for i in issues] == ["the booking on Tue Nov 3 wouldn't be at 18:30"]


def test_the_rules_say_how_to_make_several_changes_and_never_to_claim_one() -> None:
    from trip_assistant.prompts.system import SYSTEM_RULES, VIEWER_RULES

    for phrase in ("replan_day once for each day named", "find_events with add=true", "separate proposal",
                   "Never say a change was made or proposed unless"):
        assert phrase in SYSTEM_RULES and phrase not in VIEWER_RULES


def _run_tool(ctx: ToolContext, name: str, args: dict[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx))
    assert result.ok, result.content
    return json.loads(result.content)
