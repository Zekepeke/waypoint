"""A trip's assistant conversations and their messages, as stored in Firestore (camelCase on disk)."""

from __future__ import annotations

from datetime import datetime
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel

from trip_assistant.attachments.models import AttachmentKind

MessageRole = Literal["user", "assistant", "tool"]


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class StoredToolCall(_CamelModel):
    id: str
    name: str
    arguments: str


class MessageUsage(_CamelModel):
    """What the turn that produced this answer cost, summed over its model calls."""

    prompt_tokens: int = 0
    completion_tokens: int = 0
    cached_tokens: int = 0
    model: str = ""
    latency_ms: int = 0


class SharedFile(_CamelModel):
    """A file shared with a question (trip_assistant/attachments): its chip, the block the model read about it with
    that question (with the file's text when it's short), and the shorter one later turns replay (without the text,
    which read_shared_file reads when it's needed). Stored rather than re-rendered, like local_time, so a replayed
    question is the same every time."""

    id: str
    filename: str
    kind: AttachmentKind
    block: str = ""
    replay: str = ""


class NewMessage(_CamelModel):
    """A message about to be saved; the store assigns its id, seq and createdAt."""

    role: MessageRole
    content: Optional[str] = None
    # Questions: the traveler's local time as it was shown to the model ("Saturday 2026-11-07 18:30"). Stored
    # rather than re-rendered so a replayed question is byte-identical to the one first sent.
    local_time: Optional[str] = None
    tool_calls: list[StoredToolCall] = Field(default_factory=list)
    tool_call_id: Optional[str] = None
    name: Optional[str] = None
    usage: Optional[MessageUsage] = None
    change_id: Optional[str] = None  # an answer that proposed a change set (trip_assistant/changes)
    attachments: list[SharedFile] = Field(default_factory=list)  # questions: the files shared with them


class StoredMessage(NewMessage):
    id: str
    seq: int
    created_at: datetime


class Conversation(_CamelModel):
    id: str
    trip_id: str
    owner_uid: str
    title: str = ""
    created_at: datetime
    updated_at: datetime
    message_count: int = 0
    # The seq of each turn's question, so the prompt's history window can start at a turn boundary.
    turn_starts: list[int] = Field(default_factory=list)
    # Wave 3: a summary of the turns before `summary_through_turn`, which the history window no longer replays.
    summary: Optional[str] = None
    summary_through_turn: int = 0
