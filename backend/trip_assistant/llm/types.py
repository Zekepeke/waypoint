"""Chat types shared by the agent and any model provider, so nothing outside llm/client.py imports the Groq SDK."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal, Optional, Union

Role = Literal["system", "user", "assistant", "tool"]
# "none" still sends the tool list (keeping the prompt prefix identical for caching) but makes the model answer.
ToolChoice = Literal["auto", "none"]


@dataclass(frozen=True)
class ToolCall:
    """A tool call the model asked for. `arguments` is the raw JSON text the model wrote (not yet validated)."""

    id: str
    name: str
    arguments: str


@dataclass(frozen=True)
class ChatMessage:
    role: Role
    content: Optional[str] = None
    tool_calls: tuple[ToolCall, ...] = ()
    tool_call_id: Optional[str] = None  # tool messages: which call this answers
    name: Optional[str] = None  # tool messages: the tool's name


@dataclass(frozen=True)
class ToolSpec:
    """A tool as the model sees it: `parameters` is a JSON Schema object."""

    name: str
    description: str
    parameters: dict[str, object]


@dataclass
class Usage:
    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0  # part of prompt_tokens served from the provider's prompt cache

    @property
    def uncached_tokens(self) -> int:
        """What counts toward the provider's tokens-per-minute limit."""
        return max(self.prompt_tokens - self.cached_tokens, 0) + self.completion_tokens

    def add(self, other: Usage) -> None:
        self.prompt_tokens += other.prompt_tokens
        self.completion_tokens += other.completion_tokens
        self.cached_tokens += other.cached_tokens


# ---- events streamed out of one model call ----


@dataclass(frozen=True)
class TextDelta:
    text: str


@dataclass(frozen=True)
class ToolCallsReady:
    """The model finished asking for tools (sent once, after the stream has assembled every call)."""

    calls: tuple[ToolCall, ...]


@dataclass(frozen=True)
class Completed:
    model: str
    usage: Usage = field(default_factory=Usage)
    finish_reason: Optional[str] = None


LLMEvent = Union[TextDelta, ToolCallsReady, Completed]


# ---- failures the agent turns into user-facing errors ----


class LLMError(Exception):
    """Base for model-call failures."""


class LLMUnavailable(LLMError):
    """The provider is down, timed out, or rejected the request: worth a retry later."""


class LLMToolCallRejected(LLMUnavailable):
    """The provider refused a tool call the model wrote (it didn't match the tool's schema). Worth asking again."""


# What a traveler is told whenever the model is rate limited (the chat, booking import, receipts, shared files): the
# free tier's limit is shared by everyone using Waypoint, so it is busy, not broken.
BUSY_MESSAGE = "Lots of people are planning right now, try again in a minute."


class LLMBusy(LLMError):
    """Rate limited by the provider (on both models). Tell the traveler BUSY_MESSAGE."""

    def __init__(self, retry_after_s: Optional[float] = None) -> None:
        super().__init__("rate limited")
        self.retry_after_s = retry_after_s
