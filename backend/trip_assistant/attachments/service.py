"""Reading one shared file into an Attachment: checked by its content, then read the way its kind needs.

  calendar (.ics)  its events, directly (no model call)
  PDF              its text; the bookings in it picked out by the vision model. A scan (no text): its picture is read
                   like an image
  image            its text and bookings, by the vision model

When the model is busy or down, a PDF is still kept with its text (the chat can read it, just without items picked
out); an image, which has nothing without the model, is refused with a retryable error.
"""

from __future__ import annotations

import logging
import uuid
from datetime import datetime, timezone
from typing import Optional

from fastapi.concurrency import run_in_threadpool

from app.errors import AssistantUnavailable, AttachmentTooLarge, AttachmentUnreadable, AttachmentUnsupported
from app.schemas.trips import TripOut
from trip_assistant.attachments.extract import Extracted, extract
from trip_assistant.attachments.models import Attachment, AttachmentKind
from trip_assistant.attachments.readers.calendar import read_calendar
from trip_assistant.attachments.readers.image import image_data_url
from trip_assistant.attachments.readers.pdf import read_pdf
from trip_assistant.attachments.sniff import HEAD_BYTES, MAX_BYTES, sniff
from trip_assistant.llm.client import JSONCompleter
from trip_assistant.llm.types import BUSY_MESSAGE, LLMBusy, LLMError

logger = logging.getLogger(__name__)

_MAX_NAME_CHARS = 120


def check_file(data: bytes) -> AttachmentKind:
    """The file's kind, or the error the traveler sees."""
    if len(data) > MAX_BYTES:
        raise AttachmentTooLarge()
    kind = sniff(data[:HEAD_BYTES])
    if kind is None:
        raise AttachmentUnsupported()
    return kind


def clean_filename(name: Optional[str], kind: AttachmentKind) -> str:
    """The name as the traveler sees it on the chip: no folders, no control characters, not too long."""
    base = (name or "").replace("\\", "/").rsplit("/", 1)[-1]
    base = "".join(ch for ch in base if ch.isprintable()).strip()
    return base[:_MAX_NAME_CHARS] or {"image": "image", "pdf": "document.pdf", "calendar": "event.ics"}[kind]


def _destination(trip: TripOut) -> str:
    return trip.destination_summary or trip.primary_destination or ", ".join(s.name for s in trip.stops) or "the trip"


async def _extract(completer: JSONCompleter, model: str, trip: TripOut, *, text: Optional[str] = None,
                   image: Optional[str] = None) -> Extracted:
    return await extract(completer, model, destination=_destination(trip), trip_start=trip.start_date,
                         trip_end=trip.end_date, text=text, image_data_url=image)


async def read_attachment(
    data: bytes, filename: Optional[str], trip: TripOut, owner_uid: str, completer: JSONCompleter, model: str
) -> Attachment:
    kind = check_file(data)
    attachment = Attachment(id=uuid.uuid4().hex, trip_id=trip.id, owner_uid=owner_uid,
                            filename=clean_filename(filename, kind), kind=kind, size=len(data),
                            created_at=datetime.now(timezone.utc))

    if kind == "calendar":
        calendar = await run_in_threadpool(read_calendar, data, trip.start_date, trip.end_date)
        attachment.items, attachment.text, attachment.note = calendar.items, calendar.text, calendar.note
        return attachment

    if kind == "pdf":
        pdf = await run_in_threadpool(read_pdf, data)
        attachment.pages, attachment.text, attachment.note = pdf.pages, pdf.text, pdf.note
        if pdf.text:
            try:
                attachment.items = (await _extract(completer, model, trip, text=pdf.text)).items
            except LLMError:
                logger.warning("Couldn't pick the bookings out of a shared PDF (trip %s)", trip.id)
                attachment.note = "The bookings in it couldn't be picked out right now; its text can still be read."
            return attachment
        if pdf.scan is None:
            return attachment
        try:  # a scan: its picture is read like an image
            image = await run_in_threadpool(image_data_url, pdf.scan)
        except AttachmentUnreadable:
            attachment.note = "The PDF has no text to read (it may be a scan)."
            return attachment
    else:
        image = await run_in_threadpool(image_data_url, data)
    try:
        extracted = await _extract(completer, model, trip, image=image)
    except LLMError as exc:
        logger.warning("Couldn't read a shared image (trip %s): %s", trip.id, exc)
        raise AssistantUnavailable(BUSY_MESSAGE if isinstance(exc, LLMBusy)
                                   else "We couldn't read that file right now. Please try again in a minute.") from exc
    attachment.text, attachment.items = extracted.text, extracted.items
    if not extracted.text and not extracted.items:
        attachment.note = "No text could be read in it."
    return attachment
