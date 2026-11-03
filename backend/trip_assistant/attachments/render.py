"""How a shared file appears to the chat model: a short block after the question, with the items found in it (each
date given as the trip day it falls on) and the file's text when it's short (a ticket, a screenshot), so a question
about it needs no lookup. A long text is cut, and read_shared_file pages through the rest. Later turns replay a shorter
block (the items, not the text), since it goes with every question while its own is in the history window. A calendar file's text is its items again,
so it isn't repeated.
"""

from __future__ import annotations

from datetime import date
from typing import Optional

from trip_assistant.attachments.models import Attachment, AttachmentItem
from trip_assistant.conversations.models import SharedFile

MAX_BLOCK_ITEMS = 8
# A ticket, a screenshot or a booking confirmation goes in whole (up to ~1K tokens): asked about a file, the model
# answers from what's in front of it far more reliably than it decides to look further (evals, 2026-11-02).
# Later turns replay the shorter block, so only the question that shared it pays for this (up to ~2K tokens).
SHORT_TEXT_CHARS = 8000
CUT_TEXT_CHARS = 4000  # a longer text (a whole itinerary, terms): its start
_KIND_WORDS = {"image": "image", "pdf": "PDF", "calendar": "calendar file"}


def _day_label(on: Optional[date], trip_start: date, trip_end: date) -> Optional[str]:
    if on is None:
        return None
    if trip_start <= on <= trip_end:
        return f"{on.isoformat()} (Day {(on - trip_start).days + 1})"
    return f"{on.isoformat()} (not a day of this trip)"


def item_line(item: AttachmentItem, trip_start: date, trip_end: date) -> str:
    times = f"{item.start}-{item.end}" if item.start and item.end else item.start
    when = " ".join(p for p in (_day_label(item.date, trip_start, trip_end), times, item.time_zone) if p)
    where = ", ".join(p for p in (item.place, item.address) if p)
    price = f"{item.price:g} {item.currency or ''}".strip() if item.price is not None else None
    return " | ".join(p for p in (f"{item.kind}: {item.title}", when, where, price, item.notes) if p)


def shared_file(attachment: Attachment, trip_start: date, trip_end: date) -> SharedFile:
    lines = [f'[Shared file "{attachment.filename}" ({_KIND_WORDS[attachment.kind]}), file_id {attachment.id}]']
    if attachment.items:
        lines.append("Found in it:")
        lines += [f"- {item_line(item, trip_start, trip_end)}" for item in attachment.items[:MAX_BLOCK_ITEMS]]
        if len(attachment.items) > MAX_BLOCK_ITEMS:
            lines.append(f"- and {len(attachment.items) - MAX_BLOCK_ITEMS} more (read_shared_file lists them)")
    else:
        lines.append("Nothing in it that could go on an itinerary was found.")
    if attachment.note:
        lines.append(f"Note: {attachment.note}")
    replay = [*lines, "Its text: read_shared_file."] if attachment.text else list(lines)
    text = attachment.text.strip() if attachment.kind != "calendar" else ""
    if len(text) <= SHORT_TEXT_CHARS and text:
        lines.append(f"What it says:\n{text}")
    elif text:
        rest = len(text) - CUT_TEXT_CHARS
        lines.append(f"What it says, only the start: {rest} more characters follow. Before saying this file doesn't "
                     f"cover something, look in the rest with read_shared_file (file_id {attachment.id}, find: the "
                     f"words to look for):\n{text[:CUT_TEXT_CHARS]}…")
    return SharedFile(id=attachment.id, filename=attachment.filename, kind=attachment.kind, block="\n".join(lines),
                      replay="\n".join(replay))
