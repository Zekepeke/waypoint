"""One conversation turn: ask the model, run the tools it asks for, feed their results back, stream the answer.

The model gets MAX_TOOL_ROUNDS rounds of lookups; tool calls within a round run in parallel. If it asks for more,
each extra call is answered with "limit reached, answer now" instead of being run, and one more call is made.
tool_choice stays "auto" on every call: changing it between calls invalidates the provider's prompt cache. Nothing
is saved here: the turn's messages come back in TurnCompleted for the caller to store, so a failed turn leaves no
trace and the traveler can simply retry.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Optional, Union

from trip_assistant.agent.events import (
    ASSISTANT_BUSY,
    ASSISTANT_ERROR,
    ASSISTANT_UNAVAILABLE,
    AnswerDelta,
    StreamEvent,
    ToolFinished,
    ToolStarted,
    TurnFailed,
)
from trip_assistant.agent.links import clean_links, ids_in_tool_result
from trip_assistant.conversations.models import MessageUsage, NewMessage, StoredToolCall
from trip_assistant.llm.client import LLMClient
from trip_assistant.llm.types import (
    ChatMessage,
    Completed,
    LLMBusy,
    LLMToolCallRejected,
    LLMUnavailable,
    TextDelta,
    ToolCall,
    ToolCallsReady,
    Usage,
)
from trip_assistant.llm.usage import TokenBudget, log_turn
from trip_assistant.tools.registry import ToolContext, ToolRegistry, ToolResult, encode_result

logger = logging.getLogger(__name__)

MAX_TOOL_ROUNDS = 3
# A turn that can propose an edit gets one more round: an edit tool may send its draft back to be revised.
MAX_EDIT_TOOL_ROUNDS = 4
ANSWER_MAX_TOKENS = 400
# Past this, no new model call starts; each call is also bounded by the client's own timeout. Groq sometimes takes
# 12-13 s to start answering (seen in evals, 2026-10-26), so a lookup turn needs room for one slow call.
TURN_DEADLINE_S = 25.0
LOOKUP_LIMIT_REACHED = {"error": "Lookup limit reached for this question. Answer now from what you already have."}


@dataclass
class TurnResult:
    messages: list[NewMessage]  # the question, any tool calls and results, then the answer (in that order)
    answer: str
    model: str
    rounds: int
    usage: Usage = field(default_factory=Usage)
    first_token_ms: Optional[int] = None
    total_ms: int = 0


@dataclass(frozen=True)
class TurnCompleted:
    result: TurnResult


AgentEvent = Union[StreamEvent, TurnCompleted]


def _stored_calls(calls: Sequence[ToolCall]) -> list[StoredToolCall]:
    return [StoredToolCall(id=call.id, name=call.name, arguments=call.arguments) for call in calls]


def _busy_message(error: LLMBusy) -> str:
    if error.retry_after_s:
        return f"The assistant is busy right now. Try again in about {int(error.retry_after_s + 0.999)} seconds."
    return "The assistant is busy right now. Try again in a minute."


async def run_turn(
    *,
    llm: LLMClient,
    registry: ToolRegistry,
    ctx: ToolContext,
    prompt: Sequence[ChatMessage],
    question: str,
    conversation_id: str,
    budget: TokenBudget,
    tokens_per_minute: int,
    local_time: Optional[str] = None,
    known_place_ids: Optional[set[str]] = None,
    deadline_s: float = TURN_DEADLINE_S,
    max_tool_rounds: int = MAX_TOOL_ROUNDS,
) -> AsyncIterator[AgentEvent]:
    """`prompt` already ends with the question (see prompts.builder); `question` is the text to save for it.
    `known_place_ids` are the ids a place link may use besides those this turn's tools return (the itinerary's,
    and links in the replayed history); others are reduced to plain names in the saved answer."""
    known = set(known_place_ids or ())
    started = time.monotonic()
    usage = Usage()
    model = ""
    rounds = 0
    first_token_ms: Optional[int] = None
    tools_used: list[str] = []

    def finish(result_outcome: str) -> None:
        log_turn(
            trip_id=ctx.trip_id,
            conversation_id=conversation_id,
            model=model or "-",
            rounds=rounds,
            usage=usage,
            first_token_ms=first_token_ms,
            total_ms=int((time.monotonic() - started) * 1000),
            outcome=result_outcome,
            tools=tuple(tools_used),
        )

    messages = list(prompt)
    saved: list[NewMessage] = [NewMessage(role="user", content=question, local_time=local_time)]
    tools = registry.specs()
    answer_parts: list[str] = []
    rejected_calls = 0
    try:
        budget.ensure_available(tokens_per_minute)
        while True:
            if time.monotonic() - started > deadline_s:
                raise LLMUnavailable("turn deadline passed")
            answer_parts = []
            calls: tuple[ToolCall, ...] = ()
            try:
                async for event in llm.stream_chat(messages, tools, max_tokens=ANSWER_MAX_TOKENS, tool_choice="auto"):
                    if isinstance(event, TextDelta):
                        if first_token_ms is None:
                            first_token_ms = int((time.monotonic() - started) * 1000)
                        answer_parts.append(event.text)
                        yield AnswerDelta(event.text)
                    elif isinstance(event, ToolCallsReady):
                        calls = event.calls
                    elif isinstance(event, Completed):
                        usage.add(event.usage)
                        budget.record(event.usage)
                        model = event.model
            except LLMToolCallRejected:
                # The provider refused a malformed tool call before we saw it; the model usually writes a valid
                # one when asked again (sampling isn't deterministic). Twice in a turn, or after text has already
                # streamed, is a real failure.
                rejected_calls += 1
                if rejected_calls > 1 or answer_parts:
                    raise
                logger.info("Provider rejected a tool call (trip %s); asking again", ctx.trip_id)
                continue
            if not calls or rounds > max_tool_rounds:  # an answer, or still asking after being told to stop
                break

            rounds += 1
            preamble = "".join(answer_parts) or None
            messages.append(ChatMessage(role="assistant", content=preamble, tool_calls=calls))
            saved.append(NewMessage(role="assistant", content=preamble, tool_calls=_stored_calls(calls)))
            if rounds > max_tool_rounds:
                results = [ToolResult(c.id, c.name, encode_result(LOOKUP_LIMIT_REACHED), ok=False) for c in calls]
            else:
                for call in calls:
                    tools_used.append(call.name)
                    yield ToolStarted(call.id, call.name, registry.label(call))
                results = list(await asyncio.gather(*(registry.dispatch(call, ctx) for call in calls)))
            for result in results:
                known |= ids_in_tool_result(result.content)
                if rounds <= max_tool_rounds:
                    yield ToolFinished(result.call_id, result.name, result.ok)
                messages.append(
                    ChatMessage(role="tool", content=result.content, tool_call_id=result.call_id, name=result.name)
                )
                saved.append(
                    NewMessage(role="tool", content=result.content, tool_call_id=result.call_id, name=result.name)
                )
    except LLMBusy as exc:
        finish("busy")
        yield TurnFailed(ASSISTANT_BUSY, _busy_message(exc))
        return
    except LLMUnavailable as exc:
        logger.warning("Assistant model unavailable (trip %s): %s", ctx.trip_id, exc)
        finish("unavailable")
        yield TurnFailed(ASSISTANT_UNAVAILABLE, "The assistant isn't available right now. Please try again.")
        return
    except Exception:
        logger.exception("Assistant turn failed (trip %s)", ctx.trip_id)
        finish("error")
        yield TurnFailed(ASSISTANT_ERROR, "Something went wrong while answering. Please try again.")
        return

    answer = clean_links("".join(answer_parts).strip(), known)
    if not answer:
        finish("empty")
        yield TurnFailed(ASSISTANT_ERROR, "The assistant didn't come up with an answer. Please try again.")
        return

    total_ms = int((time.monotonic() - started) * 1000)
    saved.append(
        NewMessage(
            role="assistant",
            content=answer,
            usage=MessageUsage(
                prompt_tokens=usage.prompt_tokens,
                completion_tokens=usage.completion_tokens,
                cached_tokens=usage.cached_tokens,
                model=model,
                latency_ms=total_ms,
            ),
        )
    )
    finish("ok")
    yield TurnCompleted(
        TurnResult(
            messages=saved,
            answer=answer,
            model=model,
            rounds=rounds,
            usage=usage,
            first_token_ms=first_token_ms,
            total_ms=total_ms,
        )
    )
