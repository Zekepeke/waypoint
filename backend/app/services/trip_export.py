"""Downloading a trip's memories, for the people on it: its photo album as a zip of the photos, and its journal as a
zip with one Word document (.docx) per entry.

  GET /trips/{tripId}/album/download     every photo at full size, named by day and place
  GET /trips/{tripId}/journal/download   every entry the caller can see (the shared ones and their own personal ones)
  GET /trips/{tripId}/memories/download  both, in one folder named after the trip: <Trip>/Photos and <Trip>/Journal

Both still work once the trip has ended (they're reads). The album can be large (up to MAX_PHOTOS photos of up to
900 KB), so it's streamed: each photo is read and written to the zip as it goes, never the whole album in memory.
Photos are already compressed, so they're stored in the zip as they are.

A .docx is a zip of XML parts; the few a document needs are written here (Content Types, the package's relationships,
and word/document.xml), so the journal needs no library beyond the standard one.
"""

from __future__ import annotations

import io
import re
import unicodedata
import zipfile
from datetime import date, timedelta
from typing import Iterator, Optional
from xml.sax.saxutils import escape

from google.cloud.firestore import Client as FirestoreClient

from app.errors import AlbumPhotoNotFound
from app.schemas.trips import AlbumPhotoOut, JournalEntryOut, TripOut
from app.services import trip_album, trip_journal

_EXTENSIONS = {"image/jpeg": "jpg", "image/png": "png", "image/webp": "webp"}
_UNSAFE = re.compile(r"[^A-Za-z0-9 ._-]+")
MAX_NAME = 60


def safe_name(text: str, fallback: str = "trip") -> str:
    """A name that's safe in a file name on any system: letters, digits, spaces, dots, dashes and underscores (accents
    kept as their plain letter: "Belém" is "Belem")."""
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    cleaned = re.sub(r"\s+", " ", _UNSAFE.sub("", plain.replace("/", "-"))).strip(" .")
    return cleaned[:MAX_NAME].rstrip(" .") or fallback


def _day_date(trip: TripOut, day: int) -> date:
    return trip.start_date + timedelta(days=day - 1)


def _unique(name: str, taken: set[str]) -> str:
    """`name`, or `name (2)`, `name (3)`... before its extension, whichever isn't taken yet."""
    stem, dot, ext = name.rpartition(".")
    if not dot:
        stem, ext = name, ""
    candidate, n = name, 2
    while candidate.lower() in taken:
        candidate = f"{stem} ({n}){dot}{ext}"
        n += 1
    taken.add(candidate.lower())
    return candidate


def _label(day: Optional[int], place: Optional[str]) -> str:
    parts = [f"Day {day:02d}" if day else "No day"]
    if place:
        parts.append(safe_name(place, ""))
    return " - ".join(p for p in parts if p)


def photo_file_name(photo: AlbumPhotoOut, content_type: str) -> str:
    """"Day 02 - Belem Tower.jpg" (made unique in the zip by _unique)."""
    return f"{_label(photo.day, photo.location.name if photo.location else None)}.{_EXTENSIONS.get(content_type, 'jpg')}"


class _Sink(io.RawIOBase):
    """Where the zip is written as it's streamed: it holds what's been written since it was last taken. It can't seek,
    so zipfile writes each file's sizes after it (as a streamed zip does)."""

    def __init__(self) -> None:
        super().__init__()
        self._chunks: list[bytes] = []

    def writable(self) -> bool:
        return True

    def write(self, b: bytes) -> int:  # type: ignore[override]
        self._chunks.append(bytes(b))
        return len(b)

    def take(self) -> bytes:
        data, self._chunks = b"".join(self._chunks), []
        return data


def _write_photos(zf: zipfile.ZipFile, sink: _Sink, db: FirestoreClient, trip: TripOut,
                  folder: str = "") -> Iterator[bytes]:
    """Every album photo at full size into `folder` of the zip (by day, then when taken), a chunk out per photo, and
    captions.txt listing each photo's caption, place and who added it. The album is every member's to see."""
    taken: set[str] = set()
    notes: list[str] = []
    for photo in trip_album.list_photos(db, trip.id):
        try:
            data, content_type = trip_album.load_image(db, trip.id, photo.id, "full")
        except AlbumPhotoNotFound:
            continue  # removed while the zip was being made
        name = _unique(photo_file_name(photo, content_type), taken)
        zf.writestr(folder + name, data)
        details = [d for d in (
            photo.caption,
            photo.location.name if photo.location else None,
            f"added by @{photo.uploaded_by_username}" if photo.uploaded_by_username else None,
        ) if d]
        if details:
            notes.append(f"{name}: {' · '.join(details)}")
        yield sink.take()
    if notes:
        zf.writestr(folder + "captions.txt", "\n".join(notes) + "\n", compress_type=zipfile.ZIP_DEFLATED)


def album_zip(db: FirestoreClient, trip: TripOut) -> Iterator[bytes]:
    """The album's photos at full size as a zip, a chunk at a time, with captions.txt."""
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED) as zf:
        yield from _write_photos(zf, sink, db, trip)
    yield sink.take()


def memories_zip(db: FirestoreClient, trip: TripOut, caller_uid: str) -> Iterator[bytes]:
    """Everything the caller can download from the trip, in one folder named after it: <Trip>/Photos (the whole
    album, with captions.txt) and <Trip>/Journal (each entry they can see, a .docx each: the shared ones and their own
    personal ones, never another member's). Streamed, a photo at a time."""
    folder = trip_folder(trip)
    sink = _Sink()
    with zipfile.ZipFile(sink, "w", compression=zipfile.ZIP_STORED) as zf:
        yield from _write_photos(zf, sink, db, trip, f"{folder}/Photos/")
        _write_journal(zf, db, trip, caller_uid, f"{folder}/Journal/")
    yield sink.take()


def trip_folder(trip: TripOut) -> str:
    """The trip's name as a folder (and zip) name, safe on any system."""
    return safe_name(trip.name or "Trip", "Trip")


# --- The journal, an entry per .docx ---

_CONTENT_TYPES = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Types xmlns="http://schemas.openxmlformats.org/package/2006/content-types">'
    '<Default Extension="rels" ContentType="application/vnd.openxmlformats-package.relationships+xml"/>'
    '<Default Extension="xml" ContentType="application/xml"/>'
    '<Override PartName="/word/document.xml" '
    'ContentType="application/vnd.openxmlformats-officedocument.wordprocessingml.document.main+xml"/>'
    '<Override PartName="/docProps/core.xml" ContentType="application/vnd.openxmlformats-package.core-properties+xml"/>'
    '</Types>'
)
_RELS = (
    '<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
    '<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
    '<Relationship Id="rId1" '
    'Type="http://schemas.openxmlformats.org/officeDocument/2006/relationships/officeDocument" Target="word/document.xml"/>'
    '<Relationship Id="rId2" '
    'Type="http://schemas.openxmlformats.org/package/2006/relationships/metadata/core-properties" '
    'Target="docProps/core.xml"/>'
    '</Relationships>'
)
_W = "http://schemas.openxmlformats.org/wordprocessingml/2006/main"


def _xml_text(text: str) -> str:
    # Characters XML 1.0 can't hold (control characters other than tab and newlines) are dropped.
    return escape(re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f]", "", text))


def _paragraph(text: str, *, size_half_points: Optional[int] = None, bold: bool = False, color: Optional[str] = None,
               space_after: int = 120) -> str:
    props = "".join([
        "<w:b/>" if bold else "",
        f'<w:color w:val="{color}"/>' if color else "",
        f'<w:sz w:val="{size_half_points}"/><w:szCs w:val="{size_half_points}"/>' if size_half_points else "",
    ])
    run_props = f"<w:rPr>{props}</w:rPr>" if props else ""
    return (f'<w:p><w:pPr><w:spacing w:after="{space_after}"/></w:pPr>'
            f'<w:r>{run_props}<w:t xml:space="preserve">{_xml_text(text)}</w:t></w:r></w:p>')


def docx(title: str, subtitle: str, body: str, *, author: str = "Waypoint") -> bytes:
    """A Word document: a title, a grey line under it, and the body, a paragraph per line."""
    paragraphs = [
        _paragraph(title, size_half_points=36, bold=True, space_after=60),
        _paragraph(subtitle, size_half_points=20, color="6B6B6B", space_after=240),
        *(_paragraph(line) for line in body.splitlines() or [""]),
    ]
    document = (f'<?xml version="1.0" encoding="UTF-8" standalone="yes"?><w:document xmlns:w="{_W}"><w:body>'
                + "".join(paragraphs)
                + '<w:sectPr><w:pgSz w:w="12240" w:h="15840"/>'
                  '<w:pgMar w:top="1440" w:right="1440" w:bottom="1440" w:left="1440"/></w:sectPr>'
                  '</w:body></w:document>')
    core = ('<?xml version="1.0" encoding="UTF-8" standalone="yes"?>'
            '<cp:coreProperties xmlns:cp="http://schemas.openxmlformats.org/package/2006/metadata/core-properties" '
            'xmlns:dc="http://purl.org/dc/elements/1.1/">'
            f"<dc:title>{_xml_text(title)}</dc:title><dc:creator>{_xml_text(author)}</dc:creator>"
            "</cp:coreProperties>")
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("[Content_Types].xml", _CONTENT_TYPES)
        zf.writestr("_rels/.rels", _RELS)
        zf.writestr("word/document.xml", document)
        zf.writestr("docProps/core.xml", core)
    return out.getvalue()


def entry_docx(trip: TripOut, entry: JournalEntryOut) -> bytes:
    place = entry.location.name if entry.location else None
    day_date = _day_date(trip, entry.day) if entry.day else None
    when = f"{day_date:%A, %B} {day_date.day}, {day_date.year}" if day_date else None
    title = ("Final thoughts" if entry.is_final
             else " · ".join(p for p in (f"Day {entry.day}" if entry.day else None, place) if p) or trip.name or "Journal entry")
    subtitle = " · ".join(p for p in (
        trip.name,
        when,
        f"by @{entry.created_by_username}" if entry.created_by_username else None,
        f"written {entry.created_at:%b} {entry.created_at.day}, {entry.created_at.year}",
        None if entry.is_shared else "personal",
    ) if p)
    return docx(title, subtitle, entry.text, author=f"@{entry.created_by_username}" if entry.created_by_username else "Waypoint")


def entry_file_name(entry: JournalEntryOut) -> str:
    """"Day 02 - Belem Tower - by sam.docx", "Final thoughts - by sam.docx" (made unique in the zip by _unique)."""
    by = f" - by {safe_name(entry.created_by_username, '')}" if entry.created_by_username else ""
    label = "Final thoughts" if entry.is_final else _label(entry.day, entry.location.name if entry.location else None)
    return f"{label}{by}.docx"


def _write_journal(zf: zipfile.ZipFile, db: FirestoreClient, trip: TripOut, caller_uid: str, folder: str = "") -> None:
    """The journal entries the caller can see (the shared ones and their own personal ones), a .docx each, into
    `folder` of the zip, in the journal's order. Stored as they are: a .docx is already compressed."""
    taken: set[str] = set()
    for entry in trip_journal.list_entries(db, trip.id, caller_uid=caller_uid):
        zf.writestr(folder + _unique(entry_file_name(entry), taken), entry_docx(trip, entry))


def journal_zip(db: FirestoreClient, trip: TripOut, caller_uid: str) -> bytes:
    """The journal entries the caller can see, each as its own .docx, in one zip (in the journal's order)."""
    out = io.BytesIO()
    with zipfile.ZipFile(out, "w", compression=zipfile.ZIP_STORED) as zf:
        _write_journal(zf, db, trip, caller_uid)
    return out.getvalue()


def attachment(filename: str) -> dict[str, str]:
    """A Content-Disposition header that downloads as `filename` (kept to safe characters, so no quoting is needed)."""
    return {"Content-Disposition": f'attachment; filename="{filename}"', "Cache-Control": "private, no-store"}
