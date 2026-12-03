"""Request and response bodies for the assistant routes (camelCase on the wire)."""

from __future__ import annotations

import re
from collections.abc import Mapping, Sequence
from datetime import datetime
from typing import Annotated, Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator
from pydantic.alias_generators import to_camel

from trip_assistant.attachments.models import Attachment, AttachmentItem, AttachmentKind
from trip_assistant.changes.models import ChangePreview, ChangeSet, ChangeStatus, ConflictView, ProposalLine
from trip_assistant.conversations.models import Conversation, SharedFile, StoredMessage

ChangeId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
AttachmentId = Annotated[str, StringConstraints(pattern=r"^[a-f0-9]{32}$")]
ConversationId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]{0,127}$")]
Title = Annotated[str, StringConstraints(strip_whitespace=True, max_length=80)]
MAX_MESSAGE_CHARS = 2000
MAX_FILES_PER_MESSAGE = 3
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


class AttachmentOut(_CamelModel):
    """A shared file as the chat shows it once it's read: its chip, and what was found in it."""

    id: str
    filename: str
    kind: AttachmentKind
    size: int
    items: list[AttachmentItem] = Field(default_factory=list)
    pages: Optional[int] = None
    note: Optional[str] = None

    @classmethod
    def of(cls, attachment: Attachment) -> AttachmentOut:
        return cls(id=attachment.id, filename=attachment.filename, kind=attachment.kind, size=attachment.size,
                   items=attachment.items, pages=attachment.pages, note=attachment.note)


class AlternativeOut(_CamelModel):
    """A version of a conflicted change without its conflicts (Story 10), offered on the same card."""

    id: str
    label: str
    status: ChangeStatus
    preview: ChangePreview
    applied_at: Optional[datetime] = None
    undone_at: Optional[datetime] = None

    @classmethod
    def of(cls, change: ChangeSet) -> AlternativeOut:
        return cls(id=change.id, label=change.label or "; ".join(change.summary), status=change.status,
                   preview=change.preview, applied_at=change.applied_at, undone_at=change.undone_at)


class ChangeSetOut(_CamelModel):
    """A proposed change as the chat's preview card shows it: the change log, each changed day before and after,
    what it runs into and the alternatives without that, and where it stands."""

    id: str
    status: ChangeStatus
    summary: list[str]
    warnings: list[str] = Field(default_factory=list)  # proposed anyway; the card shows them
    conflicts: list[ConflictView] = Field(default_factory=list)  # the warnings, with their kind and figures
    alternatives: list[AlternativeOut] = Field(default_factory=list)
    preview: ChangePreview
    replans: bool = False  # applying it plans the itinerary again from the new settings
    lines: list[ProposalLine] = Field(default_factory=list)  # Story 12: one per change (empty: show the summary)
    left_out: list[str] = Field(default_factory=list)  # Story 12: what the proposal check left out, and why
    created_at: datetime
    applied_at: Optional[datetime] = None
    discarded_at: Optional[datetime] = None
    undone_at: Optional[datetime] = None

    @classmethod
    def of(cls, change: ChangeSet, alternatives: Sequence[ChangeSet] = ()) -> ChangeSetOut:
        return cls(id=change.id, status=change.status, summary=change.summary, warnings=change.warnings,
                   conflicts=change.conflicts, alternatives=[AlternativeOut.of(a) for a in alternatives],
                   preview=change.preview,
                   replans=change.replans, lines=change.lines, left_out=change.left_out,
                   created_at=change.created_at, applied_at=change.applied_at,
                   discarded_at=change.discarded_at, undone_at=change.undone_at)


class SharedFileOut(_CamelModel):
    """A file shared with a question, as its chip in the chat."""

    id: str
    filename: str
    kind: AttachmentKind

    @classmethod
    def of(cls, shared: SharedFile) -> SharedFileOut:
        return cls(id=shared.id, filename=shared.filename, kind=shared.kind)


class MessageOut(_CamelModel):
    """A message as the chat shows it. Tool calls and results are stored but not shown."""

    id: str
    seq: int
    role: Literal["user", "assistant"]
    content: str
    created_at: datetime
    change: Optional[ChangeSetOut] = None  # the change this answer proposed
    attachments: list[SharedFileOut] = Field(default_factory=list)  # files shared with a question

    @classmethod
    def of(cls, message: StoredMessage, change: Optional[ChangeSet] = None,
           alternatives: Sequence[ChangeSet] = ()) -> MessageOut:
        role: Literal["user", "assistant"] = "user" if message.role == "user" else "assistant"
        return cls(
            id=message.id, seq=message.seq, role=role, content=message.content or "", created_at=message.created_at,
            change=ChangeSetOut.of(change, alternatives) if change is not None else None,
            attachments=[SharedFileOut.of(f) for f in message.attachments],
        )


def visible_messages(messages: list[StoredMessage], changes: Mapping[str, ChangeSet] | None = None) -> list[MessageOut]:
    """Each turn's question and final answer, without tool results or assistant messages that only called tools.
    `changes` (by id) are attached to the answers that proposed them."""
    found = changes or {}

    def shown(message: StoredMessage) -> MessageOut:
        change = found.get(message.change_id) if message.change_id else None
        alternatives = [found[i] for i in change.alternative_ids if i in found] if change else []
        return MessageOut.of(message, change, alternatives)

    return [shown(m) for m in messages if m.role == "user" or (m.role == "assistant" and not m.tool_calls)]


class ConversationDetailOut(_CamelModel):
    conversation: ConversationOut
    messages: list[MessageOut]


class CreateConversationIn(_CamelModel):
    title: Title = ""


class RenameConversationIn(_CamelModel):
    title: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=80)]


class SendMessageIn(_CamelModel):
    # May be empty when files are shared: the files are the question.
    content: Annotated[str, StringConstraints(strip_whitespace=True, max_length=MAX_MESSAGE_CHARS)] = ""
    # The browser's current local time, so "today" and "tonight" mean the traveler's day.
    client_now: Optional[datetime] = Field(default=None)
    # Files shared with this message: ids from POST .../assistant/attachments.
    attachment_ids: list[AttachmentId] = Field(default_factory=list, max_length=MAX_FILES_PER_MESSAGE)

    @model_validator(mode="after")
    def _says_something(self) -> SendMessageIn:
        if not self.content and not self.attachment_ids:
            raise ValueError("Type a question or share a file.")
        self.attachment_ids = list(dict.fromkeys(self.attachment_ids))
        return self


def title_from_message(text: str) -> str:
    """A new conversation is named after its first question."""
    flat = re.sub(r"\s+", " ", text).strip()
    if len(flat) <= TITLE_FROM_MESSAGE_CHARS:
        return flat
    cut = flat[:TITLE_FROM_MESSAGE_CHARS].rsplit(" ", 1)[0] or flat[:TITLE_FROM_MESSAGE_CHARS]
    return cut.rstrip(" ,.;:") + "…"
