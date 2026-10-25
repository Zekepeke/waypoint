"""Request and response bodies for the assistant routes (camelCase on the wire)."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints
from pydantic.alias_generators import to_camel

from trip_assistant.conversations.models import Conversation, StoredMessage

ConversationId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
MAX_MESSAGE_CHARS = 2000
TITLE_FROM_MESSAGE_CHARS = 60


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class ConversationOut(_CamelModel):
    id: str
    title: str
    created_at: datetime
    updated_at: datetime
    message_count: int  # every stored message, tool calls and results included
    question_count: int  # the traveler's questions (turns)

    @classmethod
    def of(cls, conversation: Conversation) -> ConversationOut:
        return cls(
            id=conversation.id,
            title=conversation.title,
            created_at=conversation.created_at,
            updated_at=conversation.updated_at,
            message_count=conversation.message_count,
            question_count=len(conversation.turn_starts),
        )


class MessageOut(_CamelModel):
    """A message as the chat shows it. Tool calls and results are stored but not shown."""

    id: str
    seq: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime

    @classmethod
    def of(cls, message: StoredMessage) -> MessageOut:
        role: Literal["user", "assistant"] = "user" if message.role == "user" else "assistant"
        return cls(
            id=message.id, seq=message.seq, role=role, content=message.content or "", created_at=message.created_at
        )


def visible_messages(messages: list[StoredMessage]) -> list[MessageOut]:
    """Each turn's question and final answer, without tool results or assistant messages that only called tools."""
    return [
        MessageOut.of(message)
        for message in messages
        if message.role == "user" or (message.role == "assistant" and not message.tool_calls)
    ]


class ConversationDetailOut(_CamelModel):
    conversation: ConversationOut
    messages: list[MessageOut]


class CreateConversationIn(_CamelModel):
    title: Title = ""


class RenameConversationIn(_CamelModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class SendMessageIn(_CamelModel):
    content: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=MAX_MESSAGE_CHARS)]
    # The browser's current local time, so "today" and "tonight" mean the traveler's day.
    client_now: Optional[datetime] = Field(default=None)


def title_from_message(text: str) -> str:
    """A new conversation is named after its first question."""
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= TITLE_FROM_MESSAGE_CHARS:
        return flat
    cut = flat[:TITLE_FROM_MESSAGE_CHARS].rsplit(" ", 1)[0] or flat[:TITLE_FROM_MESSAGE_CHARS]
    return cut.rstrip(" ,.;:") + "…"
