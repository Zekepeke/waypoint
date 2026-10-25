"""A short running summary of the turns the prompt no longer replays (prompts.builder's history window), so a long
conversation keeps its thread without resending it all. Refreshed only when the window moves, every few turns,
with one small call to the cheaper fallback model."""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Optional

from trip_assistant.conversations.models import StoredMessage
from trip_assistant.llm.client import LLMClient
from trip_assistant.llm.types import ChatMessage, Completed, LLMError, TextDelta
from trip_assistant.llm.usage import TokenBudget
from trip_assistant.prompts.builder import history_messages

logger = logging.getLogger(__name__)

SUMMARY_MAX_TOKENS = 200
SUMMARY_RULES = (
    "Summarize this conversation between a traveler and their trip assistant in at most 5 short bullet points: "
    "what the traveler asked and the facts the assistant gave (days, times, places, hours). Keep any "
    "[[place:ID|Name]] links exactly as written. Add nothing that isn't in the conversation."
)


async def summarize(
    llm: LLMClient,
    previous: Optional[str],
    messages: Sequence[StoredMessage],
    budget: TokenBudget,
    model: Optional[str] = None,
) -> Optional[str]:
    """The previous summary extended with `messages` (whole turns). None if the model couldn't be asked."""
    lines = [f"Earlier summary:\n{previous}"] if previous else []
    for message in history_messages(messages):
        who = "Traveler" if message.role == "user" else "Assistant"
        lines.append(f"{who}: {message.content}")
    if not lines:
        return previous
    prompt = [ChatMessage(role="system", content=SUMMARY_RULES), ChatMessage(role="user", content="\n\n".join(lines))]
    parts: list[str] = []
    try:
        async for event in llm.stream_chat(prompt, (), max_tokens=SUMMARY_MAX_TOKENS, model=model):
            if isinstance(event, TextDelta):
                parts.append(event.text)
            elif isinstance(event, Completed):
                budget.record(event.usage)
    except LLMError as exc:
        logger.warning("Couldn't refresh the conversation summary: %s", exc)
        return None
    text = "".join(parts).strip()
    return text or None
