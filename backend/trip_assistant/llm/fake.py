"""A scripted stand-in for the model, for tests: each call replays the next script and records what it was sent."""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Sequence
from dataclasses import dataclass, field
from typing import Optional, Union

from trip_assistant.llm.types import (
    ChatMessage,
    Completed,
    LLMError,
    LLMEvent,
    TextDelta,
    ToolCall,
    ToolCallsReady,
    ToolChoice,
    ToolSpec,
    Usage,
)

# One scripted call: the events to stream, or an error to raise when the call starts.
Script = Union[list[LLMEvent], LLMError]


@dataclass
class RecordedCall:
    messages: list[ChatMessage]
    tools: list[ToolSpec]
    max_tokens: int
    tool_choice: ToolChoice
    model: Optional[str] = None


@dataclass
class ScriptedLLMClient:
    scripts: list[Script] = field(default_factory=list)
    calls: list[RecordedCall] = field(default_factory=list)

    async def stream_chat(
        self,
        messages: Sequence[ChatMessage],
        tools: Sequence[ToolSpec] = (),
        *,
        max_tokens: int = 400,
        tool_choice: ToolChoice = "auto",
        model: Optional[str] = None,
    ) -> AsyncIterator[LLMEvent]:
        self.calls.append(RecordedCall(list(messages), list(tools), max_tokens, tool_choice, model))
        if not self.scripts:
            raise AssertionError("ScriptedLLMClient ran out of scripted responses")
        script = self.scripts.pop(0)
        if isinstance(script, LLMError):
            raise script
        for event in script:
            yield event


def reply(text: str, *, prompt_tokens: int = 100, cached_tokens: int = 0, completion_tokens: int = 20) -> list[LLMEvent]:
    """A plain text answer streamed in two pieces."""
    middle = len(text) // 2
    events: list[LLMEvent] = [TextDelta(piece) for piece in (text[:middle], text[middle:]) if piece]
    events.append(Completed("fake-model", Usage(prompt_tokens, completion_tokens, cached_tokens), "stop"))
    return events


def tool_calls(*calls: tuple[str, str], prompt_tokens: int = 100) -> list[LLMEvent]:
    """A response that only asks for tools: each call is (name, arguments JSON)."""
    return [
        ToolCallsReady(tuple(ToolCall(id=f"call_{i}", name=name, arguments=args) for i, (name, args) in enumerate(calls))),
        Completed("fake-model", Usage(prompt_tokens, 10, 0), "tool_calls"),
    ]


@dataclass
class RecordedJSONCall:
    model: str
    system: str
    text: str
    image_data_url: Optional[str]
    max_tokens: int = 1500


@dataclass
class ScriptedJSONCompleter:
    """Stands in for GroqJSONCompleter: each call returns the next scripted answer (a dict, sent as JSON) or raises
    the scripted error."""

    answers: list[Union[dict[str, object], LLMError]] = field(default_factory=list)
    calls: list[RecordedJSONCall] = field(default_factory=list)

    async def complete_json(
        self, *, model: str, system: str, text: str, image_data_url: Optional[str] = None, max_tokens: int = 1500
    ) -> str:
        self.calls.append(RecordedJSONCall(model, system, text, image_data_url, max_tokens))
        if not self.answers:
            raise AssertionError("ScriptedJSONCompleter ran out of scripted answers")
        answer = self.answers.pop(0)
        if isinstance(answer, LLMError):
            raise answer
        return json.dumps(answer)
