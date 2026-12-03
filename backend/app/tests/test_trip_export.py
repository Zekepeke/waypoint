"""Downloading a trip's memories (app/services/trip_export.py): the photo album as a zip of its photos, and the journal
as a zip with one .docx per entry, for the people on the trip only."""

from __future__ import annotations

import io
import json
import zipfile

from app.services import trip_export, trip_journal
from app.tests.test_trip_album import FakeDb, _client, _image, _trip, _user


def _zip(content: bytes) -> zipfile.ZipFile:
    return zipfile.ZipFile(io.BytesIO(content))


def _upload(client, day: str, place: str, caption: str = "") -> None:  # type: ignore[no-untyped-def]
    res = client.post("/trips/t1/album", files={"photo": ("x.jpg", _image(), "image/jpeg")},
                      data={"day": day, "caption": caption, "location": json.dumps({"name": place})})
    assert res.status_code == 201, res.text


def test_the_album_downloads_as_a_zip_of_its_photos_named_by_day_and_place():
    db = FakeDb()
    _trip(db)
    client = _client(db, "friend")
    _upload(client, "2", "Belém Tower", "Sunset")
    _upload(client, "2", "Belém Tower")
    _upload(client, "1", "Alfama")
    res = client.get("/trips/t1/album/download")
    assert res.status_code == 200, res.text
    assert res.headers["content-type"] == "application/zip"
    assert res.headers["content-disposition"] == 'attachment; filename="Lisbon - Photos.zip"'
    archive = _zip(res.content)
    assert archive.namelist() == ["Day 01 - Alfama.jpg", "Day 02 - Belem Tower.jpg", "Day 02 - Belem Tower (2).jpg",
                                  "captions.txt"]
    assert archive.read("Day 01 - Alfama.jpg")[:3] == b"\xff\xd8\xff"  # the photo itself, a JPEG
    assert "Sunset" in archive.read("captions.txt").decode()


def test_an_empty_album_is_an_empty_zip():
    db = FakeDb()
    _trip(db)
    res = _client(db, "owner").get("/trips/t1/album/download")
    assert res.status_code == 200 and _zip(res.content).namelist() == []


def test_the_journal_downloads_as_one_docx_per_entry_and_only_what_you_can_see():
    db = FakeDb()
    trip = _trip(db)
    trip_journal.add_entry(db, trip, _user("friend"), "Pastéis at Belém\nThen the tower.", 2, None, is_shared=True)
    trip_journal.add_entry(db, trip, _user("friend"), "Just for me", 1, None, is_shared=False)
    trip_journal.add_entry(db, trip, _user("owner"), "Owner's secret", 1, None, is_shared=False)
    res = _client(db, "friend").get("/trips/t1/journal/download")
    assert res.status_code == 200, res.text
    assert res.headers["content-disposition"] == 'attachment; filename="Lisbon - Journal.zip"'
    archive = _zip(res.content)
    names = archive.namelist()
    assert names == ["Day 01 - by friend_name.docx", "Day 02 - by friend_name.docx"]  # not the owner's personal one
    document = _zip(archive.read("Day 02 - by friend_name.docx"))
    assert {"[Content_Types].xml", "_rels/.rels", "word/document.xml"} <= set(document.namelist())
    xml = document.read("word/document.xml").decode()
    assert "Pastéis at Belém" in xml and "Then the tower." in xml and "Owner" not in xml
    assert "Tuesday, June 2, 2026" in xml


def test_someone_not_on_the_trip_downloads_nothing():
    db = FakeDb()
    _trip(db)
    stranger = _client(db, "stranger")
    assert stranger.get("/trips/t1/album/download").status_code == 403
    assert stranger.get("/trips/t1/journal/download").status_code == 403


def test_a_docx_holds_text_xml_cant():
    doc = _zip(trip_export.docx("A <b> & c", "sub", "bell\x07 here"))
    xml = doc.read("word/document.xml").decode()
    assert "A &lt;b&gt; &amp; c" in xml and "bell here" in xml


def test_names_are_safe_in_any_file_system():
    assert trip_export.safe_name("Rome/Florence: a ✈ trip?") == "Rome-Florence a trip"
    assert trip_export.safe_name("...") == "trip"
