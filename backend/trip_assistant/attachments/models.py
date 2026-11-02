"""A file shared in the assistant chat, as stored once it's read (camelCase on disk). The file itself isn't kept:
what the assistant needs is its text and the bookings, tickets and events found in it."""

from __future__ import annotations

import datetime as dt
from typing import Literal, Optional

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic.alias_generators import to_camel

AttachmentKind = Literal["image", "pdf", "calendar"]
ItemKind = Literal["reservation", "ticket", "flight", "hotel", "event", "other"]
ITEM_KINDS: tuple[ItemKind, ...] = ("reservation", "ticket", "flight", "hotel", "event", "other")

MAX_TEXT_CHARS = 20_000  # kept for read_attachment; far under Firestore's 1 MiB document limit
MAX_ITEMS = 20


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class AttachmentItem(_CamelModel):
    """One thing in the file that could go on the itinerary: a booking, a ticket, an event. Only what the file
    shows; anything it doesn't is left empty, never guessed."""

    kind: ItemKind = "other"
    title: str
    date: Optional[dt.date] = None  # dt.date: a field named `date` hides the type in its own annotation
    start: Optional[str] = None  # "HH:MM", the venue's local time as the file gives it
    end: Optional[str] = None
    time_zone: Optional[str] = None  # set when the file gave the time in a zone that may not be the venue's ("UTC")
    place: Optional[str] = None
    address: Optional[str] = None
    price: Optional[float] = None
    currency: Optional[str] = None
    notes: Optional[str] = None

    @field_validator("start", "end")
    @classmethod
    def _clock(cls, value: Optional[str]) -> Optional[str]:
        if value is None:
            return None
        hours, _, minutes = value.strip().partition(":")
        if not (hours.isdigit() and minutes.isdigit() and int(hours) < 24 and int(minutes) < 60):
            return None
        return f"{int(hours):02d}:{int(minutes):02d}"


class Attachment(_CamelModel):
    id: str
    trip_id: str
    owner_uid: str
    filename: str
    kind: AttachmentKind
    size: int
    created_at: dt.datetime
    items: list[AttachmentItem] = Field(default_factory=list)
    text: str = ""  # what the file says, capped at MAX_TEXT_CHARS
    pages: Optional[int] = None  # PDFs
    note: Optional[str] = None  # why less was read than expected ("no text layer", "items couldn't be read")
