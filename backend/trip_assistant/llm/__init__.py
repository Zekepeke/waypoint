"""Talking to the language model: provider-neutral types, the Groq client and a scripted fake."""

from trip_assistant.llm.client import GroqLLMClient, LLMClient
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

__all__ = [
    "ChatMessage",
    "Completed",
    "GroqLLMClient",
    "LLMBusy",
    "LLMClient",
    "LLMError",
    "LLMEvent",
    "LLMToolCallRejected",
    "LLMUnavailable",
    "TextDelta",
    "ToolCall",
    "ToolCallsReady",
    "ToolChoice",
    "ToolSpec",
    "Usage",
]
