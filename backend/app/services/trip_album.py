"""A trip's shared photo album, for the people on the trip (owners, editors and viewers alike):

  trips/{tripId}/album/{photoId}          day, takenAt, location {name, placeId, lat, lng}, caption, width, height,
                                          contentType, size, uploadedBy, uploadedByUsername, createdAt
  trips/{tripId}/albumFiles/{photoId}     data (bytes), contentType: the photo
  trips/{tripId}/albumFiles/{photoId}_t   data (bytes), contentType: its thumbnail, for the album's grid

The details are kept apart from the pictures, so listing the album reads only small documents. The browser shrinks
and compresses each photo before sending it (frontend/src/lib/albumPhoto.ts); this checks it again from its bytes
(never the name or type the browser gave: a JPEG, PNG or WebP that decodes, no bigger than MAX_BYTES and MAX_SIDE),
and makes the thumbnail. Photos are added once the trip's planning is finished (it's for the trip itself, and after it). Only the trip's
members see or add photos: the images are served to a signed-in member
(GET .../album/{photoId}/image), never to anyone with the link. Whoever added a photo, or the trip's owner, can remove
it. Deleted with the trip (recursive_delete).
"""

from __future__ import annotations

import io
import uuid
from datetime import datetime, timezone
from typing import Any, Literal, Optional

from google.cloud.firestore import Client as FirestoreClient
from PIL import Image, ImageOps

from app.errors import AlbumFull, AlbumPhotoNotFound, AlbumPhotoNotYours, NotAMember, TripNotFinished
from app.repositories.trips import TRIPS
from app.schemas.trips import AlbumLocation, AlbumPhotoOut, TripOut
from app.schemas.users import UserOut
from app.services.trip_photos import _FORMATS, _sniff  # the same format checks as a trip's cover photo

ALBUM = "album"
FILES = "albumFiles"
THUMB_SUFFIX = "_t"
# Compressed in the browser to well under this (TARGET_BYTES there); a Firestore document holds at most 1 MiB.
MAX_BYTES = 900 * 1024
MAX_SIDE = 2400
MIN_SIDE = 100  # smaller than this isn't a photo worth keeping
THUMB_SIDE = 900  # the album's tiles are large: sharp on a high-density screen
MAX_PHOTOS = 500  # a trip's album, all its members together
MAX_CAPTION = 300


def check_member(trip: TripOut, caller: UserOut) -> None:
    """The album is for the people on the trip only (not visitors to a public trip)."""
    if not caller.uid or caller.uid not in trip.trip_members:
        raise NotAMember("Only the people on this trip can see or add to its photo album.")


def check_album_photo(data: bytes) -> tuple[str, int, int]:
    """(content type, width, height) of a photo fit for the album, or the error that says why it isn't."""
    from app.errors import TripPhotoTooLarge, TripPhotoUnreadable, TripPhotoUnsupported

    if len(data) > MAX_BYTES:
        raise TripPhotoTooLarge("That photo is too large, even compressed. Choose a smaller one.")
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
                raise TripPhotoUnreadable("That photo is too small to add to the album.")
            image.load()  # decodes the whole picture: a cut-off or corrupt file fails here
    except (OSError, ValueError, Image.DecompressionBombError) as exc:
        raise TripPhotoUnreadable() from exc
    return _FORMATS[kind], width, height


def thumbnail(data: bytes) -> bytes:
    """A small JPEG of the photo for the album's grid (upright, as the camera held it)."""
    with Image.open(io.BytesIO(data)) as image:
        small = ImageOps.exif_transpose(image).convert("RGB")
        small.thumbnail((THUMB_SIDE, THUMB_SIDE))
        out = io.BytesIO()
        small.save(out, "JPEG", quality=78, optimize=True)
        return out.getvalue()


def _album(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id).collection(ALBUM)


def _files(db: FirestoreClient, trip_id: str):  # type: ignore[no-untyped-def]
    return db.collection(TRIPS).document(trip_id).collection(FILES)


def _out(photo_id: str, data: dict[str, Any]) -> AlbumPhotoOut:
    return AlbumPhotoOut.model_validate({**data, "id": photo_id})


def count_photos(db: FirestoreClient, trip_id: str) -> int:
    """How many photos the album has: a count query (about one read), not reading them."""
    result = _album(db, trip_id).count().get()
    return int(result[0][0].value)


def list_photos(db: FirestoreClient, trip_id: str) -> list[AlbumPhotoOut]:
    """Every photo's details (no pictures), by day, then when taken, then when added."""
    photos = [_out(s.id, s.to_dict() or {}) for s in _album(db, trip_id).stream()]
    far = datetime.max.replace(tzinfo=timezone.utc)
    return sorted(photos, key=lambda p: (p.day or 10_000, p.taken_at or far, p.created_at))


def add_photo(
    db: FirestoreClient, trip: TripOut, caller: UserOut, data: bytes, *, day: Optional[int],
    taken_at: Optional[datetime], location: Optional[AlbumLocation], caption: Optional[str],
) -> AlbumPhotoOut:
    """Check the photo, make its thumbnail, and add it to the album. Refused (nothing saved) if anything's off."""
    check_member(trip, caller)
    if trip.finished_at is None:
        raise TripNotFinished()
    content_type, width, height = check_album_photo(data)
    if count_photos(db, trip.id) >= MAX_PHOTOS:
        raise AlbumFull()
    days = (trip.end_date - trip.start_date).days + 1
    photo_id = uuid.uuid4().hex
    now = datetime.now(timezone.utc)
    doc = {
        "day": day if day is not None and 1 <= day <= days else None,
        "takenAt": taken_at,
        "location": location.model_dump(by_alias=True) if location else None,
        "caption": (caption or "").strip()[:MAX_CAPTION] or None,
        "width": width,
        "height": height,
        "contentType": content_type,
        "size": len(data),
        "uploadedBy": caller.uid,
        "uploadedByUsername": caller.username,
        "createdAt": now,
    }
    batch = db.batch()
    batch.set(_files(db, trip.id).document(photo_id), {"data": data, "contentType": content_type})
    batch.set(_files(db, trip.id).document(photo_id + THUMB_SUFFIX),
              {"data": thumbnail(data), "contentType": "image/jpeg"})
    batch.set(_album(db, trip.id).document(photo_id), doc)  # last: listed only once its pictures are there
    batch.commit()
    return _out(photo_id, doc)


def load_image(db: FirestoreClient, trip_id: str, photo_id: str, size: Literal["thumb", "full"]) -> tuple[bytes, str]:
    snap = _files(db, trip_id).document(photo_id + (THUMB_SUFFIX if size == "thumb" else "")).get()
    data = snap.to_dict() if snap.exists else None
    if not data or not isinstance(data.get("data"), (bytes, bytearray)):
        raise AlbumPhotoNotFound()
    return bytes(data["data"]), str(data.get("contentType") or "image/jpeg")


def remove_photo(db: FirestoreClient, trip: TripOut, caller: UserOut, photo_id: str) -> None:
    """Take a photo out of the album: whoever added it, or the trip's owner."""
    check_member(trip, caller)
    snap = _album(db, trip.id).document(photo_id).get()
    if not snap.exists:
        raise AlbumPhotoNotFound()
    owner = trip.trip_members[caller.uid].role == "owner"
    if (snap.to_dict() or {}).get("uploadedBy") != caller.uid and not owner:
        raise AlbumPhotoNotYours()
    batch = db.batch()
    batch.delete(_album(db, trip.id).document(photo_id))
    batch.delete(_files(db, trip.id).document(photo_id))
    batch.delete(_files(db, trip.id).document(photo_id + THUMB_SUFFIX))
    batch.commit()
