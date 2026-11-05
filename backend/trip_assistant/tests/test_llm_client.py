"""The Groq client against a mocked HTTP transport: streaming text, assembling tool calls, usage, failover."""

import asyncio
import json
from collections.abc import Callable

import httpx
import pytest

from trip_assistant.llm.client import GroqLLMClient
from trip_assistant.llm.types import (
    ChatMessage,
    Completed,
    LLMBusy,
    LLMEvent,
    LLMToolCallRejected,
    LLMUnavailable,
    TextDelta,
    ToolCall,
    ToolCallsReady,
    ToolSpec,
)

PRIMARY = "openai/gpt-oss-120b"
FALLBACK = "openai/gpt-oss-20b"


def _chunk(model: str, delta: dict[str, object], finish: str | None = None, usage: dict[str, object] | None = None) -> str:
    body: dict[str, object] = {
        "id": "chatcmpl-1",
        "object": "chat.completion.chunk",
        "created": 1,
        "model": model,
        "choices": [{"index": 0, "delta": delta, "finish_reason": finish}],
    }
    if usage is not None:
        body["usage"] = usage
        body["x_groq"] = {"id": "req_1", "usage": usage}
    return f"data: {json.dumps(body)}\n\n"


def _sse(*chunks: str) -> httpx.Response:
    return httpx.Response(200, text="".join(chunks) + "data: [DONE]\n\n", headers={"content-type": "text/event-stream"})


Handler = Callable[[httpx.Request], httpx.Response]


def _collect(handler: Handler, tools: tuple[ToolSpec, ...] = (), fallback: str | None = FALLBACK) -> list[LLMEvent]:
    async def run() -> list[LLMEvent]:
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = GroqLLMClient("test-key", PRIMARY, fallback, max_retries=0, http_client=http)
        try:
            return [e async for e in client.stream_chat([ChatMessage(role="user", content="hi")], tools)]
        finally:
            await client.aclose()

    return asyncio.run(run())


USAGE = {
    "prompt_tokens": 120,
    "completion_tokens": 8,
    "total_tokens": 128,
    "prompt_tokens_details": {"cached_tokens": 64},
}


def test_streams_text_and_reports_usage() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _sse(
            _chunk(PRIMARY, {"role": "assistant", "content": "Hi "}),
            _chunk(PRIMARY, {"content": "there"}),
            _chunk(PRIMARY, {}, "stop", USAGE),
        )

    events = _collect(handler)

    assert events[:2] == [TextDelta("Hi "), TextDelta("there")]
    completed = events[-1]
    assert isinstance(completed, Completed)
    assert completed.model == PRIMARY
    assert (completed.usage.prompt_tokens, completed.usage.cached_tokens, completed.usage.completion_tokens) == (120, 64, 8)
    assert completed.usage.uncached_tokens == 64
    request = sent[0]
    assert request["model"] == PRIMARY
    assert request["stream"] is True
    assert request["reasoning_effort"] == "low"
    assert request["include_reasoning"] is False
    assert "tools" not in request


def test_assembles_streamed_tool_calls() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        assert body["tools"][0]["function"]["name"] == "get_day"
        assert body["tool_choice"] == "auto"
        return _sse(
            _chunk(PRIMARY, {"tool_calls": [{"index": 0, "id": "call_a", "type": "function", "function": {"name": "get_day", "arguments": '{"da'}}]}),
            _chunk(PRIMARY, {"tool_calls": [{"index": 0, "function": {"arguments": 'y": 2}'}}]}),
            _chunk(PRIMARY, {"tool_calls": [{"index": 1, "id": "call_b", "type": "function", "function": {"name": "get_weather", "arguments": '{"day": 2}'}}]}),
            _chunk(PRIMARY, {}, "tool_calls", USAGE),
        )

    tools = (ToolSpec("get_day", "d", {"type": "object"}), ToolSpec("get_weather", "w", {"type": "object"}))
    events = _collect(handler, tools)

    ready = [e for e in events if isinstance(e, ToolCallsReady)]
    assert ready == [
        ToolCallsReady((ToolCall("call_a", "get_day", '{"day": 2}'), ToolCall("call_b", "get_weather", '{"day": 2}')))
    ]


def test_rate_limited_primary_falls_back_once() -> None:
    models: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        models.append(model)
        if model == PRIMARY:
            return httpx.Response(429, json={"error": {"message": "rate limited"}}, headers={"retry-after": "7"})
        return _sse(_chunk(FALLBACK, {"content": "ok"}), _chunk(FALLBACK, {}, "stop", USAGE))

    events = _collect(handler)

    assert models == [PRIMARY, FALLBACK]
    completed = events[-1]
    assert isinstance(completed, Completed) and completed.model == FALLBACK


def test_a_server_error_on_the_primary_is_retried_on_the_primary() -> None:
    models: list[str] = []
    statuses = iter([503, 200])

    def handler(request: httpx.Request) -> httpx.Response:
        model = json.loads(request.content)["model"]
        models.append(model)
        if next(statuses) == 503:
            return httpx.Response(503, json={"error": {"message": "busy"}})
        return _sse(_chunk(model, {"content": "ok"}), _chunk(model, {}, "stop", USAGE))

    events = _collect(handler)
    assert models == [PRIMARY, PRIMARY]
    completed = events[-1]
    assert isinstance(completed, Completed) and completed.model == PRIMARY


def test_both_models_rate_limited_is_busy_with_retry_after() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}}, headers={"retry-after": "7"})

    with pytest.raises(LLMBusy) as caught:
        _collect(handler)
    assert caught.value.retry_after_s == 7.0


def test_without_fallback_a_rate_limit_is_busy() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(429, json={"error": {"message": "rate limited"}})

    with pytest.raises(LLMBusy):
        _collect(handler, fallback=None)


@pytest.mark.parametrize("status", [500, 503])
def test_server_errors_are_unavailable(status: int) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(status, json={"error": {"message": "down"}})

    with pytest.raises(LLMUnavailable):
        _collect(handler)


def test_rejected_request_is_unavailable() -> None:
    """A request Groq rejects is reported as the assistant being unavailable."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "tool_use_failed"}})

    with pytest.raises(LLMUnavailable):
        _collect(handler)


def test_a_rejected_tool_call_is_told_apart() -> None:
    """A tool call Groq rejects for bad arguments is told apart from other errors, so the turn can recover."""
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Tool call validation failed: parameters for tool "
                                                              "find_in_itinerary did not match schema",
                                                   "code": "tool_use_failed"}})

    with pytest.raises(LLMToolCallRejected):
        _collect(handler)


def test_a_tool_call_that_isnt_json_is_a_rejected_tool_call() -> None:
    # As Groq answered an eval run (2026-11-02): asked again, the model usually writes it right.
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"message": "Failed to parse tool call arguments as JSON",
                                                   "type": "invalid_request_error"}})

    with pytest.raises(LLMToolCallRejected):
        _collect(handler)


def test_connection_failure_is_unavailable() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ConnectError("no route", request=request)

    with pytest.raises(LLMUnavailable):
        _collect(handler)


def test_tool_messages_are_sent_in_openai_shape() -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content))
        return _sse(_chunk(PRIMARY, {"content": "ok"}), _chunk(PRIMARY, {}, "stop", USAGE))

    async def run() -> None:
        http = httpx.AsyncClient(transport=httpx.MockTransport(handler))
        client = GroqLLMClient("k", PRIMARY, None, max_retries=0, http_client=http)
        call = ToolCall("call_1", "get_day", '{"day":1}')
        messages = [
            ChatMessage(role="user", content="q"),
            ChatMessage(role="assistant", tool_calls=(call,)),
            ChatMessage(role="tool", content='{"day":1}', tool_call_id="call_1", name="get_day"),
        ]
        async for _ in client.stream_chat(messages, (), tool_choice="none"):
            pass
        await client.aclose()

    asyncio.run(run())
    assert sent[0]["messages"] == [
        {"role": "user", "content": "q"},
        {"role": "assistant", "tool_calls": [{"id": "call_1", "type": "function", "function": {"name": "get_day", "arguments": '{"day":1}'}}]},
        {"role": "tool", "content": '{"day":1}', "tool_call_id": "call_1", "name": "get_day"},
    ]
