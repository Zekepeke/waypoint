"""A PDF's text, page by page. A scan has no text to extract: its first page's picture is read like an image instead
(attachments/service.py)."""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass
from typing import Optional

from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.errors import AttachmentUnreadable
from trip_assistant.attachments.models import MAX_TEXT_CHARS

logger = logging.getLogger(__name__)

MAX_PAGES = 30  # a booking or ticket is a page or two; past this the rest isn't read
_MIN_TEXT_CHARS = 20  # less than this on every page: a scan, not text


@dataclass
class PdfRead:
    text: str
    pages: int
    scan: Optional[bytes] = None  # the first page's largest picture, when the PDF has no text layer
    note: Optional[str] = None


def read_pdf(data: bytes) -> PdfRead:
    try:
        reader = PdfReader(io.BytesIO(data))
        if reader.is_encrypted and not reader.decrypt(""):  # many PDFs are "encrypted" with an empty password
            raise AttachmentUnreadable("That PDF is password-protected. Share a copy without a password.")
        pages = len(reader.pages)
        texts: list[str] = []
        for number, page in enumerate(reader.pages[:MAX_PAGES], start=1):
            text = (page.extract_text() or "").strip()
            if text:
                texts.append(f"[Page {number}]\n{text}" if pages > 1 else text)
    except AttachmentUnreadable:
        raise
    except (PdfReadError, ValueError, KeyError, TypeError) as exc:
        logger.info("Couldn't read a shared PDF: %s", exc)
        raise AttachmentUnreadable("That PDF couldn't be read. It may be damaged.") from exc

    text = "\n\n".join(texts)
    read = PdfRead(text=text[:MAX_TEXT_CHARS], pages=pages)
    if len(text.strip()) < _MIN_TEXT_CHARS:
        read.text = ""
        read.scan = _largest_image(reader)
        if read.scan is None:
            read.note = "The PDF has no text to read (it may be a scan)."
    elif len(text) > MAX_TEXT_CHARS or pages > MAX_PAGES:
        read.note = "Only the start of this long PDF was read."
    return read


def _largest_image(reader: PdfReader) -> Optional[bytes]:
    try:
        images = list(reader.pages[0].images) if reader.pages else []
        return max(images, key=lambda image: len(image.data)).data if images else None
    except Exception:  # pypdf can fail on any of a scan's image encodings; the PDF is then just unread
        logger.info("Couldn't take the picture out of a scanned PDF", exc_info=True)
        return None
