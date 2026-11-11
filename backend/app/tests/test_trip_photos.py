"""A trip's own photo (PUT/GET /trips/{tripId}/photo): checked from its bytes, refused whole if anything's off."""

import io
from datetime import datetime, timezone
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app import dependencies
from app.dependencies import get_db
from app.errors import TripPhotoTooLarge, TripPhotoUnreadable, TripPhotoUnsupported
from app.main import app
from app.services import trip_photos
from app.tests.test_trips_api import _trip_doc, make_profile


def picture(fmt: str = "JPEG", size: tuple[int, int] = (800, 500), **save) -> bytes:
    out = io.BytesIO()
    Image.new("RGB", size, (30, 120, 160)).save(out, format=fmt, **save)
    return out.getvalue()


@pytest.mark.parametrize(("fmt", "content_type"), [("JPEG", "image/jpeg"), ("PNG", "image/png"), ("WEBP", "image/webp")])
def test_jpeg_png_and_webp_photos_pass(fmt, content_type):
    assert trip_photos.check_photo(picture(fmt)) == (content_type, 800, 500)


def test_a_photo_over_the_byte_cap_is_refused():
    with pytest.raises(TripPhotoTooLarge):
        trip_photos.check_photo(b"\xff\xd8\xff" + b"\0" * trip_photos.MAX_BYTES)


def test_a_photo_too_many_pixels_across_is_refused():
    with pytest.raises(TripPhotoTooLarge):
        trip_photos.check_photo(picture("PNG", (3000, 100)))


def test_a_tiny_picture_is_refused():
    with pytest.raises(TripPhotoUnreadable):
        trip_photos.check_photo(picture("PNG", (40, 40)))


@pytest.mark.parametrize("data", [b"GIF89a....", b"<svg xmlns='http://www.w3.org/2000/svg'/>", b"%PDF-1.7", b""])
def test_other_formats_are_refused_whatever_they_are_called(data):
    with pytest.raises(TripPhotoUnsupported):
        trip_photos.check_photo(data)


def test_a_cut_off_photo_is_refused():
    whole = picture("JPEG", (800, 500), quality=90)
    with pytest.raises(TripPhotoUnreadable):
        trip_photos.check_photo(whole[: len(whole) // 3])


def _client_as(uid: str, trip_doc):
    app.dependency_overrides[dependencies.require_profile] = lambda: make_profile(uid=uid)
    db = MagicMock()
    trip_ref = db.collection.return_value.document.return_value
    trip_ref.get.return_value = trip_doc
    app.dependency_overrides[get_db] = lambda: db
    return TestClient(app), db, trip_ref


def test_an_editor_sets_the_trips_photo_and_it_is_served_back():
    client, db, trip_ref = _client_as("owner-1", _trip_doc("owner-1"))
    try:
        data = picture("JPEG")
        res = client.put("/trips/trip-1/photo", files={"photo": ("holiday.jpg", data, "image/jpeg")})
        assert res.status_code == 200, res.json()
        cover = trip_ref.collection.return_value.document.return_value
        stored = cover.set.call_args.args[0]
        assert stored["data"] == data and stored["contentType"] == "image/jpeg"
        written = trip_ref.update.call_args.args[0]
        assert written["imageUrl"].startswith("http://testserver/trips/trip-1/photo?v=")
        assert written["imageCredit"] is None

        snap = MagicMock(exists=True)
        snap.to_dict.return_value = {"data": data, "contentType": "image/jpeg"}
        cover.get.return_value = snap
        served = client.get("/trips/trip-1/photo?v=1")
        assert served.status_code == 200
        assert served.headers["content-type"] == "image/jpeg"
        assert served.content == data
    finally:
        app.dependency_overrides.clear()


def test_a_file_that_isnt_a_photo_changes_nothing():
    client, db, trip_ref = _client_as("owner-1", _trip_doc("owner-1"))
    try:
        res = client.put("/trips/trip-1/photo", files={"photo": ("photo.jpg", b"GIF89a not really", "image/jpeg")})
        assert res.status_code == 415
        assert res.json()["error"]["code"] == "PHOTO_UNSUPPORTED"
        trip_ref.update.assert_not_called()
        trip_ref.collection.return_value.document.return_value.set.assert_not_called()
    finally:
        app.dependency_overrides.clear()


def test_a_viewer_cant_change_the_photo():
    viewer = {"viewer-1": {"role": "viewer", "joinedAt": datetime.now(timezone.utc).isoformat()}}
    client, db, trip_ref = _client_as("viewer-1", _trip_doc("owner-1", extra_members=viewer))
    try:
        res = client.put("/trips/trip-1/photo", files={"photo": ("p.jpg", picture(), "image/jpeg")})
        assert res.status_code == 403
        trip_ref.update.assert_not_called()
    finally:
        app.dependency_overrides.clear()
