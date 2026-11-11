"""A trip's own cover photo, chosen on the My Trips page:

  trips/{tripId}/media/cover    data (bytes), contentType, size, width, height, updatedAt, updatedBy

The browser shrinks and compresses the photo before sending it (frontend/src/lib/tripPhoto.ts); this checks it again,
from its bytes, never trusting the name or type the browser gave: a JPEG, PNG or WebP that decodes, no bigger than
MAX_BYTES and MAX_SIDE. It's served by GET /trips/{tripId}/photo (an <img> can't send a token, so that's open, like
the trip's other photos), and the trip's imageUrl points there. Deleted with the trip (recursive_delete).
"""

from __future__ import annotations

import io
from datetime import datetime, timezone
from typing import Optional

from google.cloud.firestore import Client as FirestoreClient
from PIL import Image, UnidentifiedImageError

from app.errors import TripPhotoTooLarge, TripPhotoUnreadable, TripPhotoUnsupported
from app.repositories.trips import TRIPS

MEDIA = "media"
COVER = "cover"
# Compressed in the browser to well under this (TARGET_BYTES there); a Firestore document holds at most 1 MiB.
MAX_BYTES = 400 * 1024
# The longest side, px: the browser makes it at most 1600.
MAX_SIDE = 2400
MIN_SIDE = 64

_FORMATS = {"JPEG": "image/jpeg", "PNG": "image/png", "WEBP": "image/webp"}


def _sniff(data: bytes) -> Optional[str]:
    if data.startswith(b"\xff\xd8\xff"):
        return "JPEG"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "PNG"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "WEBP"
    return None


def check_photo(data: bytes) -> tuple[str, int, int]:
    """(content type, width, height) of a photo fit to be a trip's cover, or the error that says why it isn't."""
    if len(data) > MAX_BYTES:
        raise TripPhotoTooLarge()
    kind = _sniff(data)
    if kind is None:
        raise TripPhotoUnsupported()
    try:
        with Image.open(io.BytesIO(data)) as image:  # reads the header only
            if image.format != kind:
                raise TripPhotoUnreadable()
            width, height = image.size
            if max(width, height) > MAX_SIDE:
                raise TripPhotoTooLarge("That photo is too large. Choose one under 2400 pixels on its longest side.")
            if min(width, height) < MIN_SIDE:
                raise TripPhotoUnreadable("That photo is too small to use as a trip photo.")
            image.load()  # decodes the whole picture: a cut-off or corrupt file fails here
    except (UnidentifiedImageError, OSError, ValueError, Image.DecompressionBombError) as exc:
        raise TripPhotoUnreadable() from exc
    return _FORMATS[kind], width, height


def save_photo(db: FirestoreClient, trip_id: str, data: bytes, content_type: str, width: int, height: int,
               updated_by: str) -> datetime:
    now = datetime.now(timezone.utc)
    db.collection(TRIPS).document(trip_id).collection(MEDIA).document(COVER).set({
        "data": data,
        "contentType": content_type,
        "size": len(data),
        "width": width,
        "height": height,
        "updatedAt": now,
        "updatedBy": updated_by,
    })
    return now


def load_photo(db: FirestoreClient, trip_id: str) -> Optional[tuple[bytes, str]]:
    snap = db.collection(TRIPS).document(trip_id).collection(MEDIA).document(COVER).get()
    if not snap.exists:
        return None
    doc = snap.to_dict() or {}
    data, content_type = doc.get("data"), doc.get("contentType")
    if not isinstance(data, bytes) or not isinstance(content_type, str):
        return None
    return data, content_type
