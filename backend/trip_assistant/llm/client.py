"""The model client the agent talks to, and its Groq implementation.

Groq serves open-weight models behind an OpenAI-style chat API. The free tier limits the whole account to about
8,000 tokens a minute per model, so this client keeps requests lean (no reasoning text returned) and moves to a
second model once when the first is rate limited, since Groq counts limits per model.
"""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator, Sequence
from typing import Literal, Optional, Protocol, cast

import groq
import httpx
from groq import AsyncGroq, AsyncStream, omit
from groq.types.chat import ChatCompletionChunk, ChatCompletionMessageParam, ChatCompletionToolParam

from trip_assistant.llm.types import (
    ChatMessage,
    Completed,
    LLMBusy,
    LLMError,
    LLMEvent,
    LLMToolCallRejected,
    LLMUnavailable,
    TextDelta,
    ToolCall,
    ToolCallsReady,
    ToolChoice,
    ToolSpec,
    Usage,
)

logger = logging.getLogger(__name__)

ReasoningEffort = Literal["none", "default", "low", "medium", "high"]


class LLMClient(Protocol):
    def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        max_tokens: int = 400,
        tool_choice: ToolChoice = "auto",
        model: Optional[str] = None,
    ) -> AsyncIterator[LLMEvent]:
        """Stream one model response: text deltas, then (if the model asked for tools) one ToolCallsReady, then
        Completed. `model` picks a specific model (no fallback). Raises LLMBusy or LLMUnavailable."""
        ...


def _message_payload(message: ChatMessage) -> ChatCompletionMessageParam:
    return cast(ChatCompletionMessageParam, _message_dict(message))


def _message_dict(message: ChatMessage) -> dict[str, object]:
    payload: dict[str, object] = {"role": message.role}
    if message.role == "assistant" and message.tool_calls:
        if message.content:
            payload["content"] = message.content
        payload["tool_calls"] = [
            {"id": call.id, "type": "function", "function": {"name": call.name, "arguments": call.arguments}}
            for call in message.tool_calls
        ]
        return payload
    payload["content"] = message.content or ""
    if message.role == "tool":
        payload["tool_call_id"] = message.tool_call_id
        if message.name:
            payload["name"] = message.name
    return payload


def _tool_payload(tool: ToolSpec) -> ChatCompletionToolParam:
    return {
        "type": "function",
        "function": {"name": tool.name, "description": tool.description, "parameters": tool.parameters},
    }


# Groq's words when it refuses a tool call the model wrote (one that breaks its schema, or isn't JSON at all: seen in
# evals, 2026-11-02): asking again usually gets a good one.
_REJECTED_TOOL_CALL = ("tool_use_failed", "tool call validation failed", "failed to call a function",
                       "failed to parse tool call")


def _tool_call_rejected(message: str) -> bool:
    text = message.lower()
    return any(words in text for words in _REJECTED_TOOL_CALL)


def _retry_after(exc: groq.APIStatusError) -> Optional[float]:
    value = exc.response.headers.get("retry-after")
    try:
        return float(value) if value is not None else None
    except ValueError:
        return None


class _PartialCall:
    def __init__(self) -> None:
        self.id = ""
        self.name = ""
        self.arguments = ""


class GroqLLMClient:
    def __init__(
        self,
        api_key: str,
        model: str,
        fallback_model: Optional[str] = None,
        *,
        timeout_s: float = 20.0,
        max_retries: int = 1,
        reasoning_effort: Optional[ReasoningEffort] = "low",
        temperature: float = 0.3,
        http_client: Optional[httpx.AsyncClient] = None,
    ) -> None:
        self.model = model
        self.fallback_model = fallback_model if fallback_model and fallback_model != model else None
        self.reasoning_effort = reasoning_effort
        self.temperature = temperature
        # At most one retry per answer, never a loop: with no fallback model the SDK retries a connection error,
        # 408/409/429 or 5xx once (max_retries), with backoff. With one, every call is a single attempt and the retry
        # is _open's: the fallback model on a 429, the primary again on a connection or server error.
        self._client = AsyncGroq(api_key=api_key, timeout=timeout_s, max_retries=max_retries, http_client=http_client)
        self._first_try = self._client.with_options(max_retries=0)

    async def aclose(self) -> None:
        await self._client.close()

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        max_tokens: int = 400,
        tool_choice: ToolChoice = "auto",
        model: Optional[str] = None,
    ) -> AsyncIterator[LLMEvent]:
        try:
            if model is not None:
                stream = await self._create(model, messages, tools, max_tokens, tool_choice)
            else:
                stream, model = await self._open(messages, tools, max_tokens, tool_choice)
        except groq.RateLimitError as exc:
            raise LLMBusy(_retry_after(exc)) from exc
        except (groq.APIConnectionError, groq.InternalServerError) as exc:  # APITimeoutError is a connection error
            raise LLMUnavailable(str(exc)) from exc
        except groq.APIStatusError as exc:
            if _tool_call_rejected(str(exc.message)):
                raise LLMToolCallRejected(exc.message) from exc
            logger.warning("Groq rejected the request (%s): %s", exc.status_code, exc.message)
            raise LLMUnavailable(exc.message) from exc

        partial: dict[int, _PartialCall] = {}
        usage = Usage()
        finish_reason: Optional[str] = None
        try:
            async for chunk in stream:
                chunk_usage = chunk.usage or (chunk.x_groq.usage if chunk.x_groq else None)
                if chunk_usage is not None:
                    details = chunk_usage.prompt_tokens_details
                    usage = Usage(
                        prompt_tokens=chunk_usage.prompt_tokens,
                        completion_tokens=chunk_usage.completion_tokens,
                        cached_tokens=details.cached_tokens if details else 0,
                    )
                if not chunk.choices:
                    continue
                choice = chunk.choices[0]
                finish_reason = choice.finish_reason or finish_reason
                delta = choice.delta
                if delta.content:
                    yield TextDelta(delta.content)
                for piece in delta.tool_calls or ():
                    call = partial.setdefault(piece.index, _PartialCall())
                    call.id = piece.id or call.id
                    if piece.function is not None:
                        call.name = piece.function.name or call.name
                        call.arguments += piece.function.arguments or ""
        except groq.GroqError as exc:
            if _tool_call_rejected(str(exc)):
                raise LLMToolCallRejected(str(exc)) from exc
            raise LLMUnavailable(str(exc)) from exc
        except httpx.HTTPError as exc:
            raise LLMUnavailable(str(exc)) from exc

        if partial:
            yield ToolCallsReady(
                tuple(
                    ToolCall(id=call.id or f"call_{index}", name=call.name, arguments=call.arguments or "{}")
                    for index, call in sorted(partial.items())
                )
            )
        yield Completed(model=model, usage=usage, finish_reason=finish_reason)

    async def _open(
        self, messages: Sequence[ChatMessage], tools: Sequence[ToolSpec], max_tokens: int, tool_choice: ToolChoice
    ) -> tuple[AsyncStream[ChatCompletionChunk], str]:
        """Start the stream on the primary model, or at once on the fallback model if the primary is rate limited.
        A connection or server error on the primary gets its normal retries."""
        if self.fallback_model is None:
            return await self._create(self.model, messages, tools, max_tokens, tool_choice), self.model
        try:
            return await self._create(self.model, messages, tools, max_tokens, tool_choice, first_try=True), self.model
        except groq.RateLimitError:
            logger.info("Groq rate limited %s; answering on %s", self.model, self.fallback_model)
            return (await self._create(self.fallback_model, messages, tools, max_tokens, tool_choice, first_try=True),
                    self.fallback_model)
        except (groq.APIConnectionError, groq.InternalServerError):
            return await self._create(self.model, messages, tools, max_tokens, tool_choice, first_try=True), self.model

    async def _create(
        self,
        model: str,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec],
        max_tokens: int,
        tool_choice: ToolChoice,
        first_try: bool = False,
    ) -> AsyncStream[ChatCompletionChunk]:
        reasoning = self.reasoning_effort is not None
        client = self._first_try if first_try else self._client
        return await client.chat.completions.create(
            model=model,
            messages=[_message_payload(message) for message in messages],
            stream=True,
            max_completion_tokens=max_tokens,
            temperature=self.temperature,
            tools=[_tool_payload(tool) for tool in tools] if tools else omit,
            tool_choice=tool_choice if tools else omit,
            parallel_tool_calls=True if tools and tool_choice == "auto" else omit,
            reasoning_effort=self.reasoning_effort if reasoning else omit,
            include_reasoning=False if reasoning else omit,
        )


class JSONCompleter(Protocol):
    async def complete_json(
        self, *, model: str, system: str, text: str, image_data_url: Optional[str] = None, max_tokens: int = 1500
    ) -> str:
        """One non-streamed answer in JSON mode (the raw JSON text). `image_data_url` ("data:image/jpeg;base64,...")
        goes with `text` as an image part, for a vision model. Raises LLMBusy or LLMUnavailable."""
        ...


class GroqJSONCompleter:
    """JSON-mode calls for reading shared files (trip_assistant/attachments): a different model from the chat's, so
    it has its own rate limit, and no streaming or tools."""

    def __init__(self, api_key: str, *, timeout_s: float = 45.0, http_client: Optional[httpx.AsyncClient] = None) -> None:
        # No retries of the SDK's own: complete_json retries once itself, and never on a rate limit (the caller may
        # try its fallback model instead, which is that one retry).
        self._client = AsyncGroq(api_key=api_key, timeout=timeout_s, max_retries=0, http_client=http_client)

    async def aclose(self) -> None:
        await self._client.close()

    async def complete_json(
        self, *, model: str, system: str, text: str, image_data_url: Optional[str] = None, max_tokens: int = 1500
    ) -> str:
        user: object = text
        if image_data_url is not None:
            user = [{"type": "text", "text": text}, {"type": "image_url", "image_url": {"url": image_data_url}}]
        messages = [{"role": "system", "content": system}, {"role": "user", "content": user}]
        for attempt in (1, 2):  # one retry, for a connection or server error only
            try:
                response = await self._client.chat.completions.create(
                    model=model,
                    messages=cast(list[ChatCompletionMessageParam], messages),
                    max_completion_tokens=max_tokens,
                    temperature=0,
                    response_format={"type": "json_object"},
                )
                break
            except groq.RateLimitError as exc:
                raise LLMBusy(_retry_after(exc)) from exc
            except (groq.APIConnectionError, groq.InternalServerError) as exc:
                if attempt == 2:
                    logger.warning("Groq couldn't read a shared file: %s", exc)
                    raise LLMUnavailable(str(exc)) from exc
            except groq.GroqError as exc:
                logger.warning("Groq couldn't read a shared file: %s", exc)
                raise LLMUnavailable(str(exc)) from exc
        if not response.choices:
            return "{}"
        return response.choices[0].message.content or "{}"


__all__ = ["GroqJSONCompleter", "GroqLLMClient", "JSONCompleter", "LLMClient", "LLMError"]
