"""The turn loop on its own: tool rounds, the forced final answer, and tool-call failures."""

import asyncio
from collections.abc import Mapping, Sequence

import pytest
from pydantic import BaseModel, Field

from trip_assistant.agent.events import AnswerDelta, ToolFinished, ToolStarted, TurnFailed
from trip_assistant.agent.loop import MAX_TOOL_ROUNDS, AgentEvent, TurnCompleted, run_turn
from trip_assistant.llm.fake import Script, ScriptedLLMClient, reply, tool_calls
from trip_assistant.llm.types import ChatMessage, LLMBusy
from trip_assistant.llm.usage import TokenBudget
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


def _run(llm: ScriptedLLMClient, registry: ToolRegistry, budget: TokenBudget | None = None) -> list[AgentEvent]:
    async def collect() -> list[AgentEvent]:
        events: list[AgentEvent] = []
        async for event in run_turn(
            llm=llm,
            registry=registry,
            ctx=ToolContext(trip_id="trip-1", trip=make_trip(), user_id="owner-1"),
            prompt=[ChatMessage(role="system", content="rules"), ChatMessage(role="user", content="q")],
            question="q",
            conversation_id="c1",
            budget=budget or TokenBudget(),
            tokens_per_minute=7000,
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

    # tool_choice and the tool list never change between calls: either would invalidate the provider's cache.
    assert [call.tool_choice for call in llm.calls] == ["auto"] * (MAX_TOOL_ROUNDS + 2)
    assert all(len(call.tools) == 1 for call in llm.calls)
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


def test_tool_specs_have_no_pydantic_titles() -> None:
    (spec,) = ToolRegistry([_DayTool()]).specs()
    assert spec.parameters == {
        "properties": {"day": {"minimum": 1, "type": "integer"}},
        "required": ["day"],
        "type": "object",
    }
