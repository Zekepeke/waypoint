"""Sharing a file with the assistant (Story 10): checked by its content and size, members only, and read into items.
The sample files are built here rather than kept as binaries."""

from __future__ import annotations

import io
from datetime import date

import pytest
from PIL import Image

from trip_assistant.attachments.extract import parse
from trip_assistant.attachments.readers.calendar import read_calendar
from trip_assistant.attachments.readers.pdf import read_pdf
from trip_assistant.attachments.sniff import MAX_BYTES, sniff
from trip_assistant.llm.types import LLMBusy
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import EDITOR, OUTSIDER, TRIP_ID, VIEWER, Harness

TRIP_START, TRIP_END = date(2026, 11, 2), date(2026, 11, 4)  # the fixture trip's

DINNER_ICS = b"""BEGIN:VCALENDAR\r
VERSION:2.0\r
PRODID:-//Booking//EN\r
BEGIN:VEVENT\r
UID:dinner-1@example.com\r
SUMMARY:Dinner at Le Comptoir\r
DTSTART;TZID=Europe/Paris:20261103T193000\r
DTEND;TZID=Europe/Paris:20261103T211500\r
LOCATION:Le Comptoir du Relais, 9 Carrefour de l'Odeon, 75006 Paris\r
DESCRIPTION:Table for 2\r
END:VEVENT\r
END:VCALENDAR\r
"""


def make_pdf(lines: list[str]) -> bytes:
    """A one-page PDF whose text is `lines`."""
    text = "BT /F1 12 Tf 72 720 Td 14 TL " + " ".join(f"({line}) Tj T*" for line in lines) + " ET"
    objects = [
        b"<< /Type /Catalog /Pages 2 0 R >>",
        b"<< /Type /Pages /Kids [3 0 R] /Count 1 >>",
        b"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R "
        b"/Resources << /Font << /F1 5 0 R >> >> >>",
        b"<< /Length %d >>\nstream\n%s\nendstream" % (len(text), text.encode()),
        b"<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>",
    ]
    out = io.BytesIO()
    out.write(b"%PDF-1.4\n")
    offsets = []
    for number, body in enumerate(objects, start=1):
        offsets.append(out.tell())
        out.write(b"%d 0 obj\n%s\nendobj\n" % (number, body))
    xref = out.tell()
    out.write(b"xref\n0 %d\n0000000000 65535 f \n" % (len(objects) + 1))
    out.write(b"".join(b"%010d 00000 n \n" % offset for offset in offsets))
    out.write(b"trailer\n<< /Size %d /Root 1 0 R >>\nstartxref\n%d\n%%%%EOF\n" % (len(objects) + 1, xref))
    return out.getvalue()


def make_png(width: int = 40, height: int = 20) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", (width, height), "white").save(out, format="PNG")
    return out.getvalue()


def upload(harness: Harness, data: bytes, name: str, content_type: str = "application/octet-stream",
           trip_id: str = TRIP_ID):
    return harness.client.post(harness.attachment_url(trip_id), files={"file": (name, data, content_type)})


# ---- what kind of file it is ----


@pytest.mark.parametrize(("head", "kind"), [
    (b"%PDF-1.7\n...", "pdf"),
    (b"\x89PNG\r\n\x1a\n....", "image"),
    (b"\xff\xd8\xff\xe0....", "image"),
    (b"RIFF\x00\x00\x00\x00WEBPVP8 ", "image"),
    (b"BEGIN:VCALENDAR\r\nVERSION:2.0", "calendar"),
    (b"\xef\xbb\xbf\r\n  begin:vcalendar\r\n", "calendar"),
    (b"Hello, this is a text file", None),
    (b"<html><body>", None),
    (b"PK\x03\x04", None),  # a .docx or .zip
])
def test_kind_comes_from_the_content(head: bytes, kind: str | None) -> None:
    """A file's type (image, PDF, calendar) is read from its first bytes, not from its name."""
    assert sniff(head) == kind


def test_a_renamed_text_file_is_refused(harness: Harness) -> None:
    response = upload(harness, b"not really a pdf", "booking.pdf", "application/pdf")
    assert response.status_code == 415
    assert response.json()["error"]["code"] == "UNSUPPORTED_FILE"
    assert harness.reader.calls == []


def test_a_file_over_10_mb_is_refused(harness: Harness) -> None:
    response = upload(harness, b"%PDF-1.4\n" + b"0" * MAX_BYTES, "huge.pdf", "application/pdf")
    assert response.status_code == 413
    assert response.json()["error"]["code"] == "FILE_TOO_LARGE"


def test_a_file_just_under_10_mb_is_read(harness: Harness) -> None:
    data = DINNER_ICS + b" " * (MAX_BYTES - len(DINNER_ICS))
    assert upload(harness, data, "dinner.ics").status_code == 201


def test_only_members_can_share_files(harness: Harness) -> None:
    harness.as_user(OUTSIDER)
    response = upload(harness, DINNER_ICS, "dinner.ics", "text/calendar")
    assert response.status_code == 403


def test_viewers_can_share_files(harness: Harness) -> None:
    harness.trips[TRIP_ID] = fx.trip().model_copy(update={"trip_members": {
        **fx.trip().trip_members, VIEWER: fx.trip().trip_members[EDITOR].model_copy(update={"role": "viewer"})}})
    harness.as_user(VIEWER)
    assert upload(harness, DINNER_ICS, "dinner.ics", "text/calendar").status_code == 201


# ---- reading each kind ----


def test_a_dinner_reservation_ics_is_read_without_the_model(harness: Harness) -> None:
    response = upload(harness, DINNER_ICS, "../../dinner.ics", "text/calendar")
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "calendar"
    assert body["filename"] == "dinner.ics"
    assert body["items"] == [{
        "kind": "event", "title": "Dinner at Le Comptoir", "date": "2026-11-03", "start": "19:30", "end": "21:15",
        "timeZone": None, "place": "Le Comptoir du Relais", "address": "9 Carrefour de l'Odeon, 75006 Paris",
        "price": None, "currency": None, "notes": "Table for 2",
    }]
    assert harness.reader.calls == []
    stored = harness.attachments.get(TRIP_ID, body["id"])
    assert stored is not None and stored.owner_uid == "owner-1" and "Dinner at Le Comptoir" in stored.text


def test_utc_times_move_to_the_calendars_zone_or_are_marked() -> None:
    utc_event = b"BEGIN:VEVENT\r\nSUMMARY:Louvre tickets\r\nDTSTART:20261102T090000Z\r\nEND:VEVENT\r\n"
    in_paris = read_calendar(b"BEGIN:VCALENDAR\r\nX-WR-TIMEZONE:Europe/Paris\r\n" + utc_event + b"END:VCALENDAR\r\n",
                             TRIP_START, TRIP_END)
    assert (in_paris.items[0].start, in_paris.items[0].time_zone) == ("10:00", None)
    unknown = read_calendar(b"BEGIN:VCALENDAR\r\n" + utc_event + b"END:VCALENDAR\r\n", TRIP_START, TRIP_END)
    assert (unknown.items[0].start, unknown.items[0].time_zone) == ("09:00", "UTC")


def test_a_repeating_event_gives_its_first_day_on_the_trip() -> None:
    weekly = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Walking tour\r\nDTSTART:20261031T100000\r\n"
              b"DTEND:20261031T120000\r\nRRULE:FREQ=DAILY\r\nEND:VEVENT\r\nEND:VCALENDAR\r\n")
    item = read_calendar(weekly, TRIP_START, TRIP_END).items[0]
    assert (item.date, item.start, item.end) == (date(2026, 11, 2), "10:00", "12:00")


def test_an_all_day_event_has_a_date_but_no_time() -> None:
    all_day = (b"BEGIN:VCALENDAR\r\nBEGIN:VEVENT\r\nSUMMARY:Museum pass\r\nDTSTART;VALUE=DATE:20261103\r\n"
               b"END:VEVENT\r\nEND:VCALENDAR\r\n")
    item = read_calendar(all_day, TRIP_START, TRIP_END).items[0]
    assert (item.date, item.start, item.end) == (date(2026, 11, 3), None, None)


def test_a_broken_calendar_is_unreadable(harness: Harness) -> None:
    response = upload(harness, b"BEGIN:VCALENDAR\r\nthis is not\r\n:ical", "broken.ics")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNREADABLE_FILE"


def test_a_booking_pdfs_text_is_read_and_its_items_picked_out(harness: Harness) -> None:
    pdf = make_pdf(["Musee d'Orsay - Timed entry ticket", "Tuesday 3 November 2026, 14:00", "Adult x2  EUR 32.00"])
    assert "Timed entry ticket" in read_pdf(pdf).text
    harness.reader.answers = [{"text": "", "items": [
        {"kind": "ticket", "title": "Musee d'Orsay timed entry", "date": "2026-11-03", "start": "14:00",
         "end": None, "place": "Musee d'Orsay", "price": 32, "currency": "EUR"}]}]
    response = upload(harness, pdf, "orsay.pdf", "application/pdf")
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "pdf" and body["pages"] == 1
    assert body["items"][0]["title"] == "Musee d'Orsay timed entry"
    assert (body["items"][0]["start"], body["items"][0]["price"]) == ("14:00", 32)
    call = harness.reader.calls[0]
    assert "Tuesday 3 November 2026, 14:00" in call.text and call.image_data_url is None
    assert "2026-11-02 to 2026-11-04" in call.text  # the trip's dates, for a date without a year


def test_a_pdf_is_kept_with_its_text_when_the_model_is_busy(harness: Harness) -> None:
    harness.reader.answers = [LLMBusy(10)]
    response = upload(harness, make_pdf(["Hotel du Louvre, check-in 2 November"]), "hotel.pdf")
    assert response.status_code == 201
    body = response.json()
    assert body["items"] == [] and "couldn't be picked out" in body["note"]
    assert "Hotel du Louvre" in harness.attachments.get(TRIP_ID, body["id"]).text


def test_a_damaged_pdf_is_unreadable(harness: Harness) -> None:
    response = upload(harness, b"%PDF-1.4\n garbage without objects", "broken.pdf")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "UNREADABLE_FILE"


def test_a_screenshot_is_read_by_the_vision_model(harness: Harness) -> None:
    harness.reader.answers = [{"text": "Septime  Mon 2 Nov  20:00  2 guests", "items": [
        {"kind": "reservation", "title": "Dinner at Septime", "date": "2026-11-02", "start": "8pm",
         "place": "Septime"}]}]
    response = upload(harness, make_png(), "IMG_0042.png", "image/png")
    assert response.status_code == 201
    body = response.json()
    assert body["kind"] == "image"
    # A time that isn't HH:MM is left empty rather than guessed.
    assert body["items"][0]["title"] == "Dinner at Septime" and body["items"][0]["start"] is None
    assert harness.reader.calls[0].image_data_url.startswith("data:image/jpeg;base64,")


def test_an_image_the_model_cant_read_now_is_a_retryable_error(harness: Harness) -> None:
    harness.reader.answers = [LLMBusy(10)]
    response = upload(harness, make_png(), "booking.png", "image/png")
    assert response.status_code == 503
    assert response.json()["error"]["code"] == "ASSISTANT_UNAVAILABLE"


def test_a_file_that_only_starts_like_an_image_is_unreadable(harness: Harness) -> None:
    response = upload(harness, b"\x89PNG\r\n\x1a\n" + b"\x00" * 100, "fake.png", "image/png")
    assert response.status_code == 422
    assert harness.reader.calls == []


def test_large_images_are_shrunk_for_the_model(harness: Harness) -> None:
    """A big image is scaled down to 1024 px before it's sent to the vision model."""
    harness.reader.answers = [{"text": "", "items": []}]
    upload(harness, make_png(4000, 3000), "big.png", "image/png")
    import base64
    sent = base64.b64decode(harness.reader.calls[0].image_data_url.split(",", 1)[1])
    assert max(Image.open(io.BytesIO(sent)).size) == 1024


def test_the_models_items_are_checked() -> None:
    """Booking items the model reads from a file are validated: bad fields are cleared and junk items dropped."""
    extracted = parse('{"text": 5, "items": [{"title": "Tour", "kind": "spaceflight", "date": "next friday"}, '
                      '{"kind": "ticket"}, "nonsense", {"title": "Show", "start": "21:00", "price": "free"}]}')
    assert [(i.title, i.kind, i.date) for i in extracted.items] == [("Tour", "other", None), ("Show", "other", None)]
    assert extracted.items[1].start == "21:00" and extracted.items[1].price is None
    assert extracted.text == ""
    assert parse("not json").items == []
