"""The turn loop on its own: tool rounds, the forced final answer, and tool-call failures."""

import asyncio
from collections.abc import Mapping, Sequence

import pytest
from pydantic import BaseModel, Field

from trip_assistant.agent.events import AnswerDelta, ToolFinished, ToolStarted, TurnFailed
from trip_assistant.agent.loop import MAX_TOOL_ROUNDS, AgentEvent, TurnCompleted, run_turn
from trip_assistant.llm.fake import Script, ScriptedLLMClient, reply, tool_calls
from trip_assistant.llm.types import ChatMessage, LLMBusy, LLMToolCallRejected
from trip_assistant.tests.helpers import make_trip
from trip_assistant.tools.registry import MAX_RESULT_CHARS, Tool, ToolContext, ToolRegistry


class _Args(BaseModel):
    day: int = Field(ge=1)


class _DayTool(Tool[_Args]):
    name = "get_day"
    description = "One day's schedule."
    args_model = _Args

    async def run(self, args: _Args, ctx: ToolContext) -> Mapping[str, object]:
        return {"day": args.day}


class _BrokenTool(Tool[_Args]):
    name = "broken"
    description = "Always fails."
    args_model = _Args

    async def run(self, args: _Args, ctx: ToolContext) -> Mapping[str, object]:
        raise RuntimeError("database down")


class _HugeTool(Tool[_Args]):
    name = "huge"
    description = "Returns too much."
    args_model = _Args

    async def run(self, args: _Args, ctx: ToolContext) -> Mapping[str, object]:
        return {"items": ["x" * 100] * 100}


class _WriteTool(Tool[_Args]):
    name = "delete_day"
    description = "Changes the trip."
    args_model = _Args
    read_only = False

    async def run(self, args: _Args, ctx: ToolContext) -> Mapping[str, object]:
        return {}


def _run(llm: ScriptedLLMClient, registry: ToolRegistry) -> list[AgentEvent]:
    async def collect() -> list[AgentEvent]:
        events: list[AgentEvent] = []
        async for event in run_turn(
            llm=llm,
            registry=registry,
            ctx=ToolContext(trip_id="trip-1", trip=make_trip(), user_id="owner-1"),
            prompt=[ChatMessage(role="system", content="rules"), ChatMessage(role="user", content="q")],
            question="q",
            conversation_id="c1",
        ):
            events.append(event)
        return events

    return asyncio.run(collect())


def _tool_results(events: Sequence[AgentEvent]) -> list[ToolFinished]:
    return [event for event in events if isinstance(event, ToolFinished)]


def test_parallel_calls_in_one_round_all_run() -> None:
    llm = ScriptedLLMClient([tool_calls(("get_day", '{"day":1}'), ("get_day", '{"day":2}')), reply("Done.")])
    events = _run(llm, ToolRegistry([_DayTool()]))

    assert [type(e) for e in events[:4]] == [ToolStarted, ToolStarted, ToolFinished, ToolFinished]
    tool_messages = [m for m in llm.calls[1].messages if m.role == "tool"]
    assert [m.content for m in tool_messages] == ['{"day":1}', '{"day":2}']
    completed = events[-1]
    assert isinstance(completed, TurnCompleted)
    assert completed.result.rounds == 1
    assert [m.role for m in completed.result.messages] == ["user", "assistant", "tool", "tool", "assistant"]


def test_after_max_rounds_extra_lookups_are_refused_not_run() -> None:
    scripts: list[Script] = [tool_calls(("get_day", '{"day":1}')) for _ in range(MAX_TOOL_ROUNDS + 1)]
    llm = ScriptedLLMClient([*scripts, reply("Final.")])
    events = _run(llm, ToolRegistry([_DayTool()]))

    # tool_choice and the tool list never change while tools are offered (either would invalidate the provider's
    # cache); once the rounds are spent, the calls go without tools so the model answers.
    assert [call.tool_choice for call in llm.calls] == ["auto"] * (MAX_TOOL_ROUNDS + 2)
    assert [len(call.tools) for call in llm.calls] == [1] * MAX_TOOL_ROUNDS + [0, 0]
    assert len(_tool_results(events)) == MAX_TOOL_ROUNDS  # the refused round isn't shown as a lookup
    assert "Lookup limit reached" in (llm.calls[-1].messages[-1].content or "")
    completed = events[-1]
    assert isinstance(completed, TurnCompleted)
    assert completed.result.answer == "Final."


def test_still_asking_after_the_limit_is_an_error() -> None:
    scripts: list[Script] = [tool_calls(("get_day", '{"day":1}')) for _ in range(MAX_TOOL_ROUNDS + 2)]
    events = _run(ScriptedLLMClient(scripts), ToolRegistry([_DayTool()]))
    assert isinstance(events[-1], TurnFailed)
    assert events[-1].code == "ASSISTANT_ERROR"


def test_bad_arguments_and_unknown_tools_come_back_as_errors() -> None:
    llm = ScriptedLLMClient(
        [tool_calls(("get_day", '{"day": 0}'), ("get_day", "not json"), ("nope", "{}")), reply("Sorry.")]
    )
    events = _run(llm, ToolRegistry([_DayTool()]))

    assert [r.ok for r in _tool_results(events)] == [False, False, False]
    contents = [m.content or "" for m in llm.calls[1].messages if m.role == "tool"]
    assert "Invalid arguments: day:" in contents[0]
    assert "Invalid arguments: arguments must be a JSON object" in contents[1]
    assert "There is no tool named nope." in contents[2]
    assert isinstance(events[-1], TurnCompleted)


def test_a_failing_tool_tells_the_model_not_to_guess() -> None:
    llm = ScriptedLLMClient([tool_calls(("broken", '{"day":1}')), reply("I couldn't look that up.")])
    events = _run(llm, ToolRegistry([_BrokenTool()]))

    assert [r.ok for r in _tool_results(events)] == [False]
    assert "Don't guess" in (llm.calls[1].messages[-1].content or "")


def test_tool_results_are_capped() -> None:
    """A huge tool result is cut off before it goes back to the model, so one lookup can't flood the prompt."""
    llm = ScriptedLLMClient([tool_calls(("huge", '{"day":1}')), reply("ok")])
    _run(llm, ToolRegistry([_HugeTool()]))
    content = llm.calls[1].messages[-1].content or ""
    assert len(content) <= MAX_RESULT_CHARS + len("...[truncated]")
    assert content.endswith("...[truncated]")


def test_empty_answer_is_an_error() -> None:
    events = _run(ScriptedLLMClient([reply("")]), ToolRegistry())
    assert events == [TurnFailed("ASSISTANT_ERROR", "The assistant didn't come up with an answer. Please try again.")]


def test_provider_rate_limit_is_busy_with_retry_hint() -> None:
    events = _run(ScriptedLLMClient([LLMBusy(retry_after_s=12.2)]), ToolRegistry())
    assert events == [TurnFailed("ASSISTANT_BUSY", "The assistant is busy right now. Try again in about 13 seconds.")]


def test_answer_text_streams_as_deltas() -> None:
    events = _run(ScriptedLLMClient([reply("Hello there")]), ToolRegistry())
    assert [e.text for e in events if isinstance(e, AnswerDelta)] == ["Hello", " there"]


def test_registry_refuses_tools_that_change_the_trip() -> None:
    with pytest.raises(ValueError, match="read-only"):
        ToolRegistry([_WriteTool()])
    assert len(ToolRegistry([_WriteTool()], allow_writes=True)) == 1


def test_the_model_sees_loose_schemas_but_calls_are_still_validated() -> None:
    """The provider rejects a whole turn when a call breaks the schema it was given, so the model gets types and
    descriptions only; our own validation (with the full rules) answers a bad call with what to fix."""
    (spec,) = ToolRegistry([_DayTool()]).specs()
    assert spec.parameters == {"properties": {"day": {"type": "integer"}}, "required": ["day"], "type": "object"}
    llm = ScriptedLLMClient([tool_calls(("get_day", '{"day": 0}')), reply("Which day?")])
    _run(llm, ToolRegistry([_DayTool()]))
    assert "greater than or equal to 1" in (llm.calls[1].messages[-1].content or "")


def test_a_property_named_like_a_schema_keyword_is_kept() -> None:
    class Args(BaseModel):
        title: str
        pattern: str = Field(min_length=1)

    class T(Tool[Args]):
        name, description, args_model = "t", "d", Args

        async def run(self, args: Args, ctx: ToolContext) -> Mapping[str, object]:
            return {}

    (spec,) = ToolRegistry([T()]).specs()
    assert spec.parameters["properties"] == {"title": {"type": "string"}, "pattern": {"type": "string"}}


def test_a_tool_call_the_provider_rejects_is_asked_again_once() -> None:
    llm = ScriptedLLMClient([LLMToolCallRejected("tool call validation failed"),
                             tool_calls(("get_day", '{"day": 2}')), reply("Day 2.")])
    events = _run(llm, ToolRegistry([_DayTool()]))
    assert isinstance(events[-1], TurnCompleted) and events[-1].result.answer == "Day 2."
    twice = ScriptedLLMClient([LLMToolCallRejected("x"), LLMToolCallRejected("x")])
    failed = _run(twice, ToolRegistry([_DayTool()]))[-1]
    assert isinstance(failed, TurnFailed) and failed.code == "ASSISTANT_UNAVAILABLE"


def test_place_ids_written_out_are_dropped_from_the_answer() -> None:
    from trip_assistant.agent.links import clean_links

    assert clean_links("The last stop is the Musée d'Orsay (place_id p_orsay).", {"p_orsay"}) == (
        "The last stop is the Musée d'Orsay.")
    assert clean_links("See [[place:p_orsay|Orsay]] (Place ID: p_orsay) at 15:00.", {"p_orsay"}) == (
        "See [[place:p_orsay|Orsay]] at 15:00.")


def test_places_the_answer_names_are_linked_even_when_the_model_doesnt_link_them() -> None:
    from trip_assistant.agent.links import link_names, merge_names, names_in_tool_result

    result = ('{"options":[{"place_id":"osm_1","name":"Escribà","fit":"good"},'
              '{"place_id":"osm_2","name":"La Tertulia"},{"place_id":"osm_3","name":"Bar"}]}')
    names: dict[str, str | None] = {}
    merge_names(names, names_in_tool_result(result))
    merge_names(names, {"Taberna del Bierzo": "osm_9"})
    answer = ("Swap **Taberna Del Bierzo** for Escribà or la tertulia; [[place:osm_1|Escribà]] is best. "
              "The Bar nearby closes early. Escribàs aren't a thing.")
    assert link_names(answer, names) == (
        "Swap [[place:osm_9|Taberna Del Bierzo]] for [[place:osm_1|Escribà]] or [[place:osm_2|la tertulia]]; "
        "[[place:osm_1|Escribà]] is best. The Bar nearby closes early. Escribàs aren't a thing.")

    # As gpt-oss writes them: a no-break hyphen, a narrow no-break space.
    merge_names(names, {"Sainte-Chapelle": "p_sainte", "Closed Mondays Gallery": "p_mon"})
    assert link_names("Sainte\u2011Chapelle or Closed\u202fMondays Gallery", names) == (
        "[[place:p_sainte|Sainte\u2011Chapelle]] or [[place:p_mon|Closed\u202fMondays Gallery]]")

    merge_names(names, {"La Tertulia": "osm_other"})  # two places with one name: which is meant? Neither.
    assert link_names("La Tertulia", names) == "La Tertulia"


def test_the_call_after_the_last_tool_round_can_only_answer() -> None:
    llm = ScriptedLLMClient([tool_calls(("get_day", '{"day": 1}'))] * MAX_TOOL_ROUNDS + [reply("Day 1 is set.")])
    _run(llm, ToolRegistry([_DayTool()]))
    assert [len(call.tools) for call in llm.calls] == [1] * MAX_TOOL_ROUNDS + [0]


def test_a_refused_edit_is_explained_without_the_tools_instructions() -> None:
    # Seen live (2026-11-04): with no answer from the model, the traveler was shown the whole problem, instructions to
    # the model included ("use op book with new_place ... propose it as a must-visit with propose_trip_change").
    from trip_assistant.agent.loop import for_traveler
    from trip_assistant.tools.write.plan import NOT_FOUND

    problem = NOT_FOUND.format(ref="Teatro dell'Opera di Roma - Scuola di Danza")
    assert for_traveler(problem) == "'Teatro dell'Opera di Roma - Scuola di Danza' isn't one of this trip's places."
    assert for_traveler("A trip can have at most 10 must-visit places.") == (
        "A trip can have at most 10 must-visit places.")
    own = ("Sainte-Chapelle is a must-visit Ana added, so only they can take it off the list. Tell the traveler that, "
           "and offer to change something else.")
    assert for_traveler(own) == "Sainte-Chapelle is a must-visit Ana added, so only they can take it off the list."
