"""At most one retry per model answer, never a loop: counted at the HTTP transport, with the clients' own defaults."""

import asyncio
import json

import httpx
import pytest

from trip_assistant.llm.client import GroqJSONCompleter, GroqLLMClient
from trip_assistant.llm.types import ChatMessage, LLMBusy, LLMUnavailable

PRIMARY = "openai/gpt-oss-120b"
FALLBACK = "openai/gpt-oss-20b"


def _always(status: int, sent: list[str]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content)["model"])
        return httpx.Response(status, json={"error": {"message": "nope"}}, headers={"retry-after": "0"})

    return httpx.MockTransport(handler)


def _chat(status: int, fallback: str | None) -> list[str]:
    sent: list[str] = []

    async def run() -> None:
        http = httpx.AsyncClient(transport=_always(status, sent))
        client = GroqLLMClient("test-key", PRIMARY, fallback, http_client=http)
        try:
            async for _ in client.stream_chat([ChatMessage(role="user", content="hi")]):
                pass
        finally:
            await client.aclose()

    with pytest.raises((LLMBusy, LLMUnavailable)):
        asyncio.run(run())
    return sent


@pytest.mark.parametrize(("status", "fallback", "expected"), [
    (429, FALLBACK, [PRIMARY, FALLBACK]),  # the retry is the fallback model
    (503, FALLBACK, [PRIMARY, PRIMARY]),  # the retry is the primary again
    (429, None, [PRIMARY, PRIMARY]),  # the SDK's one retry
    (503, None, [PRIMARY, PRIMARY]),
])
def test_a_chat_answer_is_tried_twice_at_most(status: int, fallback: str | None, expected: list[str]) -> None:
    assert _chat(status, fallback) == expected


def _read(status: int) -> tuple[list[str], BaseException]:
    sent: list[str] = []

    async def run() -> None:
        http = httpx.AsyncClient(transport=_always(status, sent))
        completer = GroqJSONCompleter("test-key", http_client=http)
        try:
            await completer.complete_json(model="extract", system="s", text="t")
        finally:
            await completer.aclose()

    with pytest.raises((LLMBusy, LLMUnavailable)) as caught:
        asyncio.run(run())
    return sent, caught.value


def test_reading_a_file_isnt_retried_when_rate_limited() -> None:
    sent, error = _read(429)  # the caller's fallback model, if it has one, is the retry
    assert sent == ["extract"] and isinstance(error, LLMBusy)


def test_reading_a_file_is_retried_once_when_the_provider_fails() -> None:
    sent, error = _read(503)
    assert sent == ["extract", "extract"] and isinstance(error, LLMUnavailable)
