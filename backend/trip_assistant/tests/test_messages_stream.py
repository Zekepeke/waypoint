"""Sending a message: the answer streams as SSE, and a turn is saved only when it succeeds."""

from collections.abc import Mapping

from pydantic import BaseModel, Field

from app.config import Settings, get_settings
from app.main import app
from trip_assistant.api.dependencies import get_llm_client, get_tool_registry
from trip_assistant.agent.summary import SUMMARY_RULES
from trip_assistant.llm.fake import Script, reply, tool_calls
from trip_assistant.llm.types import LLMUnavailable, Usage
from trip_assistant.tests.helpers import Harness, event_names, parse_sse
from trip_assistant.tools.registry import Tool, ToolContext, ToolRegistry


def _new_conversation(harness: Harness) -> str:
    return str(harness.client.post(harness.url(), json={}).json()["id"])


def _send(harness: Harness, conversation_id: str, content: str) -> list[tuple[str, dict[str, object]]]:
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": content})
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    return parse_sse(response.text)


def test_answer_streams_then_turn_is_saved(harness: Harness) -> None:
    harness.llm.scripts = [reply("Your trip runs Nov 6 to 8.", prompt_tokens=300, cached_tokens=200)]
    conversation_id = _new_conversation(harness)

    events = _send(harness, conversation_id, "  When is my trip?  ")

    assert event_names(events) == ["delta", "delta", "done"]
    streamed = "".join(str(data["text"]) for name, data in events if name == "delta")
    done = events[-1][1]
    message = done["message"]
    assert isinstance(message, dict)
    assert message["content"] == streamed == "Your trip runs Nov 6 to 8."
    assert message["role"] == "assistant"
    assert done["usage"] == {
        "promptTokens": 300,
        "cachedTokens": 200,
        "completionTokens": 20,
        "model": "fake-model",
        "latencyMs": done["usage"]["latencyMs"],  # type: ignore[index]
    }

    detail = harness.client.get(harness.url(f"/{conversation_id}")).json()
    assert detail["conversation"]["title"] == "When is my trip?"
    assert detail["conversation"]["messageCount"] == 2
    assert detail["conversation"]["questionCount"] == 1
    assert [(m["role"], m["content"]) for m in detail["messages"]] == [
        ("user", "When is my trip?"),
        ("assistant", "Your trip runs Nov 6 to 8."),
    ]
    stored = harness.store.list_messages("trip-1", conversation_id)
    assert stored[-1].usage is not None and stored[-1].usage.cached_tokens == 200


def test_prompt_has_rules_trip_and_history_in_order(harness: Harness) -> None:
    harness.llm.scripts = [reply("First answer."), reply("Second answer.")]
    conversation_id = _new_conversation(harness)
    _send(harness, conversation_id, "First question")
    _send(harness, conversation_id, "Second question")

    first, second = harness.llm.calls
    system = second.messages[0]
    assert system.role == "system"
    assert system.content is not None
    assert system.content.startswith("You are Waypoint's trip assistant.")
    assert "Name: Paris Long Weekend" in system.content
    assert "Dates: 2026-11-02 to 2026-11-04 (3 days)" in system.content
    assert "- Day 3 (Wed 2026-11-04, Paris): 10:00-11:30 Musée Rodin" in system.content
    # The system message is identical turn to turn, so the provider can serve it from cache.
    assert first.messages[0] == system
    assert [(m.role, m.content) for m in second.messages[1:]] == [
        ("user", "First question"),
        ("assistant", "First answer."),
        ("user", "Second question"),
    ]


def test_title_is_kept_after_the_first_turn(harness: Harness) -> None:
    harness.llm.scripts = [reply("a"), reply("b")]
    conversation_id = _new_conversation(harness)
    _send(harness, conversation_id, "What's open near the Louvre on day 2 in the evening after dinner, roughly?")
    _send(harness, conversation_id, "And day 3?")
    title = harness.store.get("trip-1", conversation_id).title  # type: ignore[union-attr]
    assert title == "What's open near the Louvre on day 2 in the evening after…"


def test_model_failure_streams_an_error_and_saves_nothing(harness: Harness) -> None:
    harness.llm.scripts = [LLMUnavailable("connection reset")]
    conversation_id = _new_conversation(harness)

    events = _send(harness, conversation_id, "When is my trip?")

    assert events == [
        (
            "error",
            {
                "code": "ASSISTANT_UNAVAILABLE",
                "message": "The assistant isn't available right now. Please try again.",
                "retryable": True,
            },
        )
    ]
    assert harness.store.list_messages("trip-1", conversation_id) == []
    assert harness.store.get("trip-1", conversation_id).title == ""  # type: ignore[union-attr]


def test_questions_are_never_held_back_by_tokens_spent_earlier(harness: Harness) -> None:
    # Two big turns back to back: the second is asked at once (only the provider's own limit can say busy).
    harness.llm.scripts = [reply("First.", prompt_tokens=12_000), reply("Second.", prompt_tokens=12_000)]
    conversation_id = _new_conversation(harness)
    _send(harness, conversation_id, "One")
    events = _send(harness, conversation_id, "Two")
    assert event_names(events)[-1] == "done"
    assert len(harness.llm.calls) == 2


def test_per_user_message_limit(harness: Harness) -> None:
    """Sending more messages a minute than allowed gets a 429 RATE_LIMITED error."""
    app.dependency_overrides[get_settings] = lambda: Settings(chat_messages_per_minute=1, groq_api_key="test")
    harness.llm.scripts = [reply("ok")]
    conversation_id = _new_conversation(harness)

    _send(harness, conversation_id, "one")
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "two"})

    assert response.status_code == 429
    assert response.json()["error"]["code"] == "RATE_LIMITED"


def test_missing_groq_key_is_503(harness: Harness) -> None:
    del app.dependency_overrides[get_llm_client]
    app.dependency_overrides[get_settings] = lambda: Settings(groq_api_key="")
    conversation_id = _new_conversation(harness)

    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "hi"})

    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"


def test_empty_message_is_rejected(harness: Harness) -> None:
    conversation_id = _new_conversation(harness)
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "   "})
    assert response.status_code == 422
    assert harness.llm.calls == []


class _DayArgs(BaseModel):
    day: int = Field(ge=1)


class _DayTool(Tool[_DayArgs]):
    name = "get_day"
    description = "One day's schedule."
    args_model = _DayArgs

    def label(self, args: _DayArgs) -> str:
        return f"Checking day {args.day}"

    async def run(self, args: _DayArgs, ctx: ToolContext) -> Mapping[str, object]:
        return {"day": args.day, "trip": ctx.trip.name, "first": {"name": "Louvre", "start": "09:00"}}


def test_tool_round_trip_streams_status_and_saves_every_message(harness: Harness) -> None:
    app.dependency_overrides[get_tool_registry] = lambda: ToolRegistry([_DayTool()])
    harness.llm.scripts = [tool_calls(("get_day", '{"day": 3}')), reply("The Louvre at 09:00.")]
    conversation_id = _new_conversation(harness)

    events = _send(harness, conversation_id, "What's my first stop on day 3?")

    assert event_names(events) == ["tool_start", "tool_end", "delta", "delta", "done"]
    assert events[0][1] == {"callId": "call_0", "name": "get_day", "label": "Checking day 3"}
    assert events[1][1] == {"callId": "call_0", "name": "get_day", "ok": True}
    tool_message = harness.llm.calls[1].messages[-1]
    assert tool_message.role == "tool"
    assert tool_message.content == '{"day":3,"trip":"Paris Long Weekend","first":{"name":"Louvre","start":"09:00"}}'

    stored = harness.store.list_messages("trip-1", conversation_id)
    assert [(m.seq, m.role) for m in stored] == [(0, "user"), (1, "assistant"), (2, "tool"), (3, "assistant")]
    assert stored[1].tool_calls[0].name == "get_day"
    visible = harness.client.get(harness.url(f"/{conversation_id}")).json()["messages"]
    assert [m["role"] for m in visible] == ["user", "assistant"]

    # The next turn replays the question and answer only: the tool traffic was for answering that question.
    harness.llm.scripts = [reply("At 09:00.")]
    _send(harness, conversation_id, "When?")
    replay = harness.llm.calls[2].messages
    assert [(m.role, m.content) for m in replay[1:]] == [
        ("user", "What's my first stop on day 3?"),
        ("assistant", "The Louvre at 09:00."),
        ("user", "When?"),
    ]


def _send_at(harness: Harness, conversation_id: str, content: str, client_now: str) -> None:
    response = harness.client.post(
        harness.url(f"/{conversation_id}/messages"), json={"content": content, "clientNow": client_now}
    )
    assert parse_sse(response.text)[-1][0] == "done"


def test_each_prompt_starts_with_the_previous_one(harness: Harness) -> None:
    """What makes provider-side prompt caching possible: turn N+1's prompt begins with exactly turn N's."""
    harness.llm.scripts = [reply(f"Answer {n}.") for n in range(3)]
    conversation_id = _new_conversation(harness)
    _send_at(harness, conversation_id, "Question 0", "2026-11-07T09:00:00-05:00")
    _send_at(harness, conversation_id, "Question 1", "2026-11-07T09:05:00-05:00")
    _send_at(harness, conversation_id, "Question 2", "2026-11-07T18:30:00-05:00")

    prompts = [call.messages for call in harness.llm.calls]
    for earlier, later in zip(prompts, prompts[1:]):
        assert later[: len(earlier)] == earlier
    assert prompts[2][1].content == "(Sent Saturday 2026-11-07 09:00 traveler's local time)\nQuestion 0"
    assert prompts[2][-1].content == "(Sent Saturday 2026-11-07 18:30 traveler's local time)\nQuestion 2"


def test_history_window_moves_in_jumps_and_summarizes_what_it_drops(harness: Harness) -> None:
    app.dependency_overrides[get_settings] = lambda: Settings(chat_messages_per_minute=100, groq_api_key="test",
                                                              groq_fallback_model="small-model")
    turns = 13
    # The window moves before turns 8 and 12: each time, the turns it moves past are summarized in one call right
    # after the answer before (turns 7 and 11), so the next question doesn't wait on it.
    scripts: list[Script] = [reply(f"Answer {n}.") for n in range(8)]
    scripts += [reply("- Asked about questions 0 to 3.")]
    scripts += [reply(f"Answer {n}.") for n in range(8, 12)]
    scripts += [reply("- Asked about questions 0 to 7.")]
    scripts += [reply("Answer 12.")]
    harness.llm.scripts = scripts
    conversation_id = _new_conversation(harness)
    for n in range(turns):
        _send(harness, conversation_id, f"Question {n}")

    summary_calls = [c for c in harness.llm.calls if c.messages[0].content == SUMMARY_RULES]
    answer_calls = [c for c in harness.llm.calls if c.messages[0].content != SUMMARY_RULES]
    assert len(summary_calls) == 2 and all(c.model == "small-model" and c.tools == [] for c in summary_calls)
    assert "Traveler: Question 0" in (summary_calls[0].messages[1].content or "")

    replayed = [sum(1 for m in call.messages if m.role == "user") - 1 for call in answer_calls]
    # 4 to 7 past turns once there are enough, and the window jumps by 4 turns at a time.
    assert replayed == [0, 1, 2, 3, 4, 5, 6, 7, 4, 5, 6, 7, 4]
    first_replayed = [call.messages[1].content for call in answer_calls]
    assert first_replayed[8:12] == ["Question 4"] * 4
    assert first_replayed[12] == "Question 8"
    assert "# Earlier in this conversation\n- Asked about questions 0 to 3." in (answer_calls[8].messages[0].content or "")
    for n in (8, 9, 10):  # within a window, each prompt still begins with the previous one
        earlier, later = answer_calls[n].messages, answer_calls[n + 1].messages
        assert later[: len(earlier)] == earlier
    conversation = harness.store.get("trip-1", conversation_id)
    assert conversation is not None
    assert (conversation.summary, conversation.summary_through_turn) == ("- Asked about questions 0 to 7.", 8)
