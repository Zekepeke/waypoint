"""What kind of file an upload is, decided from its first bytes: never from its name or the Content-Type the browser
sent, which a renamed file gets wrong."""

from __future__ import annotations

from typing import Optional

from trip_assistant.attachments.models import AttachmentKind

MAX_BYTES = 10 * 1024 * 1024  # 10 MB
HEAD_BYTES = 64  # enough for every signature below, after a calendar's leading whitespace

_CALENDAR = b"BEGIN:VCALENDAR"


def sniff(head: bytes) -> Optional[AttachmentKind]:
    """The kind of file `head` (its first bytes) starts, or None for anything that isn't an image, PDF or calendar."""
    if head.startswith(b"%PDF-"):
        return "pdf"
    if head.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image"
    if head.startswith(b"\xff\xd8\xff"):
        return "image"
    if head[:4] == b"RIFF" and head[8:12] == b"WEBP":
        return "image"
    text = head.removeprefix(b"\xef\xbb\xbf").lstrip(b" \t\r\n")
    if text[: len(_CALENDAR)].upper() == _CALENDAR:
        return "calendar"
    return None
