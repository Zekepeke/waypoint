"""The edit tools on the fixture Paris trip: each builds the turn's change draft and never touches the trip.

Day 1 (Mon): Louvre 09:00-11:30 (must-visit), Bistro Lunch 12:30-13:30 (meal), Musée d'Orsay 15:00-17:00.
Day 2 (Tue): Eiffel Tower 10:00-12:00, Dinner Place 19:00-20:15 (meal). Day 3 (Wed): Musée Rodin 10:00-11:30.
"""

import asyncio
import json
from collections.abc import Mapping
from datetime import date
from typing import Any
from unittest.mock import MagicMock

from recommendation_system.config import get_recommender_config
from recommendation_system.schemas import Day
from trip_assistant.agent.events import ToolFinished
from trip_assistant.agent.loop import run_turn
from trip_assistant.changes.draft import build_preview
from trip_assistant.changes.verify import verify_plan
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.llm.fake import ScriptedLLMClient, reply, tool_calls
from trip_assistant.llm.types import ChatMessage, ToolCall
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tools.read import READ_TOOLS
from trip_assistant.tools.registry import ToolContext, ToolRegistry
from trip_assistant.tools.write import WRITE_TOOLS

REGISTRY = ToolRegistry([*READ_TOOLS, *WRITE_TOOLS], allow_writes=True)


def _ctx() -> ToolContext:
    snap = build_snapshot(fx.trip(), fx.days(), fx.latest())
    return ToolContext(trip_id="trip-1", trip=fx.trip(), user_id="owner-1", db=MagicMock(), snapshot=snap,
                       today=date(2026, 10, 30), preloaded_places=fx.recommendations())


def _call(ctx: ToolContext, name: str, args: Mapping[str, object]) -> dict[str, Any]:
    result = asyncio.run(REGISTRY.dispatch(ToolCall("c1", name, json.dumps(args)), ctx))
    assert result.ok, result.content
    return json.loads(result.content)


def _day(ctx: ToolContext, number: int) -> list[tuple[str, str, str]]:
    assert ctx.change_draft.days is not None
    day = next(d for d in ctx.change_draft.days if d.day_index + 1 == number)
    return [(a.name, a.start_time, a.end_time) for a in day.activities]


def test_write_tools_need_a_writable_registry() -> None:
    assert all(not tool.read_only for tool in WRITE_TOOLS)
    try:
        ToolRegistry(WRITE_TOOLS)
    except ValueError:
        pass
    else:
        raise AssertionError("a read-only registry accepted an edit tool")


def test_proposing_never_writes_to_the_trip() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": "Musée d'Orsay"}]})
    assert out["ok"] is True and out["change_log"] == ["Remove Musée d'Orsay from day 1"]
    assert ctx.db.method_calls == []  # type: ignore[union-attr]
    assert [a.name for a in ctx.snapshot.days[0].activities] == ["Louvre Museum", "Bistro Lunch", "Musée d'Orsay"]  # type: ignore[union-attr]
    assert _day(ctx, 1) == [("Louvre Museum", "09:00", "11:30"), ("Bistro Lunch", "12:30", "13:30")]
    edit = ctx.change_draft.plan_edit()
    assert edit is not None and [len(d.activities) for d in edit.days] == [2, 2, 1]


def test_add_takes_the_first_free_slot_that_leaves_time_to_get_there() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "add", "new_place": "Sainte-Chapelle", "day": 2}]})
    assert out["ok"] is True, out
    names = [name for name, _, _ in _day(ctx, 2)]
    assert names == ["Eiffel Tower", "Sainte-Chapelle", "Dinner Place"]
    start = _day(ctx, 2)[1][1]
    assert "12:00" < start < "19:00"


def test_only_the_trips_own_places_can_be_added() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "add", "new_place": "Notre-Dame", "day": 2}]})
    assert out["ok"] is False and "isn't one of this trip's places" in out["problems"][0]


def test_a_swapped_in_place_takes_the_slot_and_warns_if_its_closed() -> None:
    # Musée d'Orsay is on Monday; the gallery is closed Mondays: it's swapped in as asked, with a warning.
    closed = _call(_ctx(), "propose_plan_change",
                   {"ops": [{"op": "replace", "stop": "Orsay", "new_place": "Closed Mondays Gallery"}]})
    assert closed["ok"] is True and any("closed on Mondays" in w for w in closed["warnings"])
    # Musée Rodin is on Wednesday, when it's open: it takes Rodin's slot exactly, with nothing to warn about.
    ctx = _ctx()
    swapped = _call(ctx, "propose_plan_change",
                    {"ops": [{"op": "replace", "stop": "p_rodin", "new_place": "p_monclosed"}]})
    assert swapped["ok"] is True and "warnings" not in swapped
    assert _day(ctx, 3) == [("Closed Mondays Gallery", "10:00", "11:30")]


def test_the_names_models_reach_for_are_accepted() -> None:
    ctx = _ctx()
    # As gpt-oss wrote it in an eval run: "type", "remove", "add", and a field the tool doesn't have.
    out = _call(ctx, "propose_plan_change", {"ops": [
        {"type": "replace", "remove": "Musée Rodin", "add": "Sainte-Chapelle", "day": 3, "slot": "10:00-11:30"}]})
    assert out["ok"] is True, out
    assert _day(ctx, 3) == [("Sainte-Chapelle", "10:00", "11:30")]
    # And as it wrote it in another: "from_place" / "to_place".
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [
        {"type": "replace", "from_place": "p_rodin", "to_place": "p_sainte", "time": "10:00-11:30"}]})
    assert out["ok"] is True, out
    # A call missing what it needs is answered with the shape to use.
    out = _call(_ctx(), "propose_plan_change", {"ops": [{"op": "replace", "new_place": "Sainte-Chapelle"}]})
    assert out["ok"] is False and '"op":"replace","stop"' in out["problems"][0]


def test_an_edit_that_changes_nothing_is_refused() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Louvre", "day": 1, "start": "09:00"}]})
    assert out["ok"] is False and "where it is" in out["problems"][0]
    assert ctx.change_draft.is_empty


def test_a_move_within_its_day_needs_a_time() -> None:
    # "Dinner a bit later": the first free slot (12:25) would be earlier, so the model has to say when.
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Dinner Place"}]})
    assert out["ok"] is False and "Say what time Dinner Place should start" in out["problems"][0]


def test_moving_to_a_day_its_closed_is_proposed_with_a_warning() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Louvre", "day": 2}]})
    assert out["ok"] is True, out
    assert any("closed on Tuesdays" in w for w in out["warnings"])
    assert "Louvre Museum" in [name for name, _, _ in _day(ctx, 2)]
    assert ctx.change_draft.warnings == out["warnings"]


def test_move_and_retime() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [
        {"op": "move", "stop": "Musée d'Orsay", "day": 3, "start": "14:00"},
        {"op": "retime", "stop": "Eiffel Tower", "start": "14:00"},
    ]})
    assert out["ok"] is True, out
    assert ("Musée d'Orsay", "14:00", "16:00") in _day(ctx, 3)
    assert _day(ctx, 2)[0] == ("Eiffel Tower", "14:00", "16:00")
    assert out["change_log"] == ["Move Musée d'Orsay from day 1 to day 3, 14:00-16:00",
                                 "Move Eiffel Tower on day 2 to 14:00-16:00"]


def test_a_visit_without_time_to_get_there_is_proposed_with_a_warning() -> None:
    ctx = _ctx()
    # Rodin ends 11:30 across town; Orsay starting the same minute is what was asked, so it's proposed as asked.
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Orsay", "day": 3, "start": "11:30"}]})
    assert out["ok"] is True, out
    assert ("Musée d'Orsay", "11:30", "13:30") in _day(ctx, 3)
    assert any("takes about" in w for w in out["warnings"])


def test_a_later_call_that_fixes_a_warning_clears_it() -> None:
    ctx = _ctx()
    _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Louvre", "day": 2}]})
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "move", "stop": "Louvre", "day": 3, "start": "13:00"}]})
    assert out["ok"] is True, out
    assert "warnings" not in out and ctx.change_draft.warnings == []


def test_a_day_past_its_pace_is_proposed_as_asked() -> None:
    ctx = _ctx()
    # Day 1 already has two activities; the fixture trip is relaxed or moderate, and a third and fourth go on anyway.
    out = _call(ctx, "propose_plan_change", {"ops": [
        {"op": "add", "new_place": "Sainte-Chapelle", "day": 1, "start": "17:30"},
        {"op": "move", "stop": "Musée Rodin", "day": 1, "start": "19:30"},
    ]})
    assert out["ok"] is True, out
    assert not any("pace" in w for w in out.get("warnings", []))
    assert len(_day(ctx, 1)) == 5


def test_a_start_before_the_usual_day_is_proposed_as_asked() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "retime", "stop": "Musée Rodin", "start": "06:30"}]})
    assert out["ok"] is True, out
    assert _day(ctx, 3)[0] == ("Musée Rodin", "06:30", "08:00")


def test_removing_a_must_visit_is_proposed_with_a_warning() -> None:
    ctx = _ctx()
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": "Louvre"}]})
    assert out["ok"] is True, out
    assert any("must-visit" in w for w in out["warnings"])


def test_edits_in_one_turn_add_up_to_one_change_set() -> None:
    ctx = _ctx()
    _call(ctx, "propose_plan_change", {"ops": [{"op": "remove", "stop": "Musée d'Orsay"}]})
    out = _call(ctx, "propose_plan_change", {"ops": [{"op": "add", "new_place": "Musée d'Orsay", "day": 3}]})
    assert out["ok"] is True, out
    assert len(ctx.change_draft.summary) == 2
    assert ctx.change_draft.days is not None
    preview = build_preview(ctx.snapshot.days, ctx.change_draft.days)  # type: ignore[union-attr]
    assert [d.day_number for d in preview.days] == [1, 3]
    assert [(v.name, v.change) for v in preview.days[0].before][-1] == ("Musée d'Orsay", "moved")
    assert [(v.name, v.change) for v in preview.days[1].after][-1] == ("Musée d'Orsay", "moved")


def test_relax_day_suggests_what_to_keep_but_drops_what_its_told() -> None:
    ctx = _ctx()
    rules = _call(ctx, "relax_day", {"day": 1})
    avoid = {s["name"]: s.get("avoid_dropping") for s in rules["stops"]}
    assert avoid == {"Louvre Museum": "must-visit", "Bistro Lunch": "meal", "Musée d'Orsay": None}
    assert rules["activities_now"] == 2 and rules["suggest_keep"] == 1
    assert ctx.change_draft.is_empty

    # A meal or a must-visit goes if that's what the traveler wants dropped.
    meal = _call(_ctx(), "relax_day", {"day": 1, "drop": ["Bistro Lunch"]})
    assert meal["ok"] is True, meal
    must = _call(_ctx(), "relax_day", {"day": 1, "drop": ["Louvre Museum"]})
    assert must["ok"] is True and any("must-visit" in w for w in must["warnings"])

    done = _call(ctx, "relax_day", {"day": 1, "drop": ["Musée d'Orsay"]})
    assert done["ok"] is True
    assert done["change_log"] == ["Make day 1 more relaxed: drop Musée d'Orsay"]
    assert [name for name, _, _ in _day(ctx, 1)] == ["Louvre Museum", "Bistro Lunch"]


def test_pace_is_no_limit_but_relaxing_must_lighten_the_day() -> None:
    before = fx.days()
    louvre, lunch, orsay = before[0].activities
    extra = [orsay.model_copy(update={"place_id": f"p_x{i}", "name": f"Extra {i}", "start_time": f"{17 + i}:30",
                                      "end_time": f"{17 + i}:45", "travel_minutes_from_previous": 0})
             for i in range(2)]
    busier = [before[0].model_copy(update={"activities": [louvre, lunch, orsay, *extra]}), *before[1:]]
    assert verify_plan(before, busier).problems == []
    unchanged: list[Day] = fx.days()
    assert any("isn't more relaxed" in p for p in verify_plan(before, unchanged, MONDAY).problems)
    no_lunch = [before[0].model_copy(update={"activities": [louvre, orsay]}), *before[1:]]
    assert verify_plan(before, no_lunch, MONDAY).problems == []


MONDAY = fx.MONDAY


def test_suggestions_for_a_slot_are_open_then() -> None:
    ctx = _ctx()
    out = _call(ctx, "get_suggestions", {"day": 1, "instead_of": "Orsay", "categories": ["art", "landmark"]})
    assert out["swap_out"]["name"] == "Musée d'Orsay" and out["slot"] == "15:00-17:00"
    names = [o["name"] for o in out["options"]]
    assert "Sainte-Chapelle" in names and "Closed Mondays Gallery" not in names


def test_a_turn_with_the_fake_model_builds_the_draft() -> None:
    llm = ScriptedLLMClient([
        tool_calls(("relax_day", '{"day": 1}')),
        tool_calls(("relax_day", '{"day": 1, "drop": ["Musée d\'Orsay"]}')),
        reply("I've drafted a lighter day 1: Musée d'Orsay comes out. Apply it when you're happy."),
    ])
    ctx = _ctx()

    async def collect() -> list[object]:
        return [event async for event in run_turn(
            llm=llm, registry=REGISTRY, ctx=ctx,
            prompt=[ChatMessage(role="system", content="rules"), ChatMessage(role="user", content="relax day 1")],
            question="relax day 1", conversation_id="c1")]

    events = asyncio.run(collect())
    assert all(e.ok for e in events if isinstance(e, ToolFinished))
    assert ctx.change_draft.summary == ["Make day 1 more relaxed: drop Musée d'Orsay"]
    assert ctx.db.method_calls == []  # type: ignore[union-attr]


def _turn(llm: ScriptedLLMClient, ctx: ToolContext, question: str) -> list[object]:
    async def collect() -> list[object]:
        return [event async for event in run_turn(
            llm=llm, registry=REGISTRY, ctx=ctx,
            prompt=[ChatMessage(role="system", content="rules"), ChatMessage(role="user", content=question)],
            question=question, conversation_id="c1",
            max_tool_rounds=4)]

    return asyncio.run(collect())


def test_an_answer_that_only_describes_a_draft_is_sent_back_for_a_real_proposal() -> None:
    from trip_assistant.agent.events import AnswerReset
    from trip_assistant.agent.loop import NO_PROPOSAL_MADE, TurnCompleted

    llm = ScriptedLLMClient([
        reply("Here's the draft change: replace Musée Rodin with Sainte-Chapelle on day 3."),
        tool_calls(("propose_plan_change", '{"ops":[{"op":"replace","stop":"Musée Rodin","new_place":"Sainte-Chapelle"}]}')),
        reply("Proposed: Sainte-Chapelle instead of Musée Rodin on day 3. Tap Apply to make it so."),
    ])
    ctx = _ctx()
    events = _turn(llm, ctx, "yes, draft it")
    assert any(isinstance(e, AnswerReset) for e in events)
    assert ctx.change_draft.summary == ["Swap Musée Rodin for Sainte-Chapelle on day 3, 10:00-11:30"]
    assert llm.calls[1].messages[-1].content == NO_PROPOSAL_MADE
    done = next(e for e in events if isinstance(e, TurnCompleted))
    assert done.result.answer.startswith("Proposed:")
    assert all(m.content != NO_PROPOSAL_MADE for m in done.result.messages)  # the nudge isn't saved


def test_ordinary_answers_and_explained_failures_are_left_alone() -> None:
    from trip_assistant.agent.events import AnswerReset

    llm = ScriptedLLMClient([reply("Day 3 starts at Musée Rodin at 10:00.")])
    assert not any(isinstance(e, AnswerReset) for e in _turn(llm, _ctx(), "what's first on day 3?"))
    # The edit tool ran and refused; explaining why isn't a missing proposal.
    llm = ScriptedLLMClient([
        tool_calls(("propose_plan_change", '{"ops":[{"op":"add","new_place":"Notre-Dame","day":2}]}')),
        reply("I couldn't draft that: Notre-Dame isn't one of this trip's places."),
    ])
    assert not any(isinstance(e, AnswerReset) for e in _turn(llm, _ctx(), "add Notre-Dame to day 2"))
    assert len(llm.calls) == 2


def test_a_turn_that_ends_without_text_is_asked_for_its_answer_once() -> None:
    from trip_assistant.agent.loop import NO_ANSWER_GIVEN, TurnCompleted

    llm = ScriptedLLMClient([
        tool_calls(("propose_plan_change", '{"ops":[{"op":"add","new_place":"Notre-Dame","day":2}]}')),
        reply(""),
        reply("Notre-Dame isn't one of this trip's places, so I can't add it."),
    ])
    events = _turn(llm, _ctx(), "add Notre-Dame to day 2")
    assert llm.calls[2].messages[-1].content == NO_ANSWER_GIVEN
    done = next(e for e in events if isinstance(e, TurnCompleted))
    assert "isn't one of this trip's places" in done.result.answer


def test_when_the_model_gives_no_answer_the_tools_results_answer() -> None:
    from trip_assistant.agent.loop import TurnCompleted
    from trip_assistant.llm.types import LLMUnavailable

    # The edit was refused, then the model fails to answer at all: the refusal is the answer.
    llm = ScriptedLLMClient([
        tool_calls(("propose_plan_change", '{"ops":[{"op":"add","new_place":"Notre-Dame","day":2}]}')),
        LLMUnavailable("Tool choice is none, but model called a tool"),
    ])
    done = next(e for e in _turn(llm, _ctx(), "add Notre-Dame to day 2") if isinstance(e, TurnCompleted))
    assert done.result.answer.startswith("I couldn't make that change: 'Notre-Dame' isn't one of this trip's places")
    # A change was drafted, then nothing came back twice: the draft is described.
    ctx = _ctx()
    llm = ScriptedLLMClient([tool_calls(("relax_day", '{"day":1,"drop":["Musée d\'Orsay"]}')), reply(""), reply("")])
    done = next(e for e in _turn(llm, ctx, "relax day 1") if isinstance(e, TurnCompleted))
    assert done.result.answer.startswith("I've drafted this change: Make day 1 more relaxed")


def test_adding_a_planned_place_says_to_move_it() -> None:
    out = _call(_ctx(), "propose_plan_change", {"ops": [{"op": "add", "new_place": "Musée d'Orsay", "day": 3}]})
    assert out["ok"] is False
    assert "already in the itinerary (day 1, 15:00)" in out["problems"][0] and '"op":"move"' in out["problems"][0]
