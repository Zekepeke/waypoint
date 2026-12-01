"""A trip's shared photo album (app/services/trip_album.py, /trips/{tripId}/album): its members add photos (checked
from their bytes, a thumbnail made), see them by day, and remove their own; nobody else sees any of it."""

from __future__ import annotations

import io
import json
from datetime import datetime, timezone
from typing import Any, Optional

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from app.dependencies import get_db, optional_profile, require_profile
from app.errors import AlbumFull, AlbumPhotoNotYours, NotAMember, TripPhotoTooLarge, TripPhotoUnreadable, TripPhotoUnsupported
from app.main import app
from app.schemas.trips import AlbumLocation, TripOut
from app.schemas.users import UserOut
from app.services import trip_album

T0 = datetime(2026, 5, 1, tzinfo=timezone.utc)


def _image(kind: str = "JPEG", size: tuple[int, int] = (1200, 800), noise: bool = False) -> bytes:
    image = Image.new("RGB", size, (40, 120, 200))
    if noise:
        image = Image.effect_noise(size, 120).convert("RGB")
    out = io.BytesIO()
    image.save(out, kind)
    return out.getvalue()


# --- A small in-memory Firestore: get/set/stream/delete, batches, and count queries ---

class Snap:
    def __init__(self, path: str, data: Optional[dict[str, Any]]) -> None:
        self.id, self._data, self.exists = path.rsplit("/", 1)[-1], data, data is not None

    def to_dict(self) -> Optional[dict[str, Any]]:
        return None if self._data is None else dict(self._data)


class Doc:
    def __init__(self, store: dict[str, dict[str, Any]], path: str) -> None:
        self.store, self.path, self.id = store, path, path.rsplit("/", 1)[-1]

    def collection(self, name: str) -> "Col":
        return Col(self.store, f"{self.path}/{name}")

    def get(self, **_: Any) -> Snap:
        return Snap(self.path, self.store.get(self.path))

    def set(self, data: dict[str, Any], merge: bool = False) -> None:
        if merge and self.path in self.store:
            self.store[self.path].update(data)
        else:
            self.store[self.path] = dict(data)

    def delete(self) -> None:
        self.store.pop(self.path, None)


class Count:
    def __init__(self, n: int) -> None:
        self.value = n


class Col:
    def __init__(self, store: dict[str, dict[str, Any]], path: str) -> None:
        self.store, self.path = store, path

    def document(self, doc_id: str) -> Doc:
        return Doc(self.store, f"{self.path}/{doc_id}")

    def _paths(self) -> list[str]:
        depth = self.path.count("/") + 1
        return sorted(p for p in self.store if p.startswith(self.path + "/") and p.count("/") == depth)

    def stream(self, **_: Any):  # type: ignore[no-untyped-def]
        return [Snap(p, self.store[p]) for p in self._paths()]

    def count(self) -> "Col":
        return self

    def get(self):  # type: ignore[no-untyped-def]
        return [[Count(len(self._paths()))]]


class Batch:
    def __init__(self, store: dict[str, dict[str, Any]]) -> None:
        self.store, self.ops = store, []  # type: ignore[var-annotated]

    def set(self, ref: Doc, data: dict[str, Any]) -> None:
        self.ops.append(("set", ref, data))

    def delete(self, ref: Doc) -> None:
        self.ops.append(("delete", ref, None))

    def commit(self) -> None:
        for op, ref, data in self.ops:
            if op == "set":
                self.store[ref.path] = dict(data)
            else:
                self.store.pop(ref.path, None)


class FakeDb:
    def __init__(self) -> None:
        self.store: dict[str, dict[str, Any]] = {}

    def collection(self, name: str) -> Col:
        return Col(self.store, name)

    def batch(self) -> Batch:
        return Batch(self.store)


def _user(uid: str) -> UserOut:
    return UserOut(uid=uid, username=f"{uid}_name", email=f"{uid}@example.com", auth_provider="password", created_at=T0)


def _trip(db: Optional[FakeDb] = None, *, public: bool = False, finished: bool = True) -> TripOut:
    doc = {
        "id": "t1", "name": "Lisbon", "tripType": "destination", "startDate": "2026-06-01", "endDate": "2026-06-05",
        "isRoundTrip": False, "visibility": "public" if public else "private", "isPublic": public,
        "destinationSummary": "Lisbon, Portugal", "preferences": {"budget": 1000},
        "tripMembers": {"owner": {"userId": "owner", "username": "o", "role": "owner", "joinedAt": T0},
                        "friend": {"userId": "friend", "username": "f", "role": "viewer", "joinedAt": T0}},
        "memberIds": ["owner", "friend"], "createdAt": T0, "updatedAt": T0,
        "finishedAt": T0 if finished else None,
    }
    if db is not None:
        db.store["trips/t1"] = doc
    return TripOut.model_validate(doc)


# --- Checking a photo ---

@pytest.mark.parametrize("kind", ["JPEG", "PNG", "WEBP"])
def test_jpeg_png_and_webp_are_taken(kind):
    content_type, width, height = trip_album.check_album_photo(_image(kind))
    assert (width, height) == (1200, 800) and content_type.startswith("image/")


def test_other_files_are_refused_from_their_bytes():
    with pytest.raises(TripPhotoUnsupported):
        trip_album.check_album_photo(b"GIF89a" + b"\0" * 200)
    with pytest.raises(TripPhotoUnsupported):
        trip_album.check_album_photo(b"%PDF-1.7 not a photo")
    with pytest.raises(TripPhotoUnreadable):
        trip_album.check_album_photo(_image()[:400])  # cut off


def test_too_big_or_too_small_is_refused():
    with pytest.raises(TripPhotoTooLarge):
        trip_album.check_album_photo(b"\xff\xd8\xff" + b"\0" * (trip_album.MAX_BYTES + 1))
    with pytest.raises(TripPhotoTooLarge):
        trip_album.check_album_photo(_image(size=(3000, 1000)))
    with pytest.raises(TripPhotoUnreadable):
        trip_album.check_album_photo(_image(size=(80, 80)))


def test_the_thumbnail_is_a_small_jpeg():
    thumb = trip_album.thumbnail(_image(size=(1600, 1200)))
    with Image.open(io.BytesIO(thumb)) as image:
        assert image.format == "JPEG" and max(image.size) == trip_album.THUMB_SIDE


# --- The album ---

def test_a_member_adds_a_photo_with_its_day_place_and_caption():
    db = FakeDb()
    trip = _trip(db)
    where = AlbumLocation(name="Belém Tower", place_id="p1", lat=38.69, lng=-9.21)
    added = trip_album.add_photo(db, trip, _user("friend"), _image(), day=2, taken_at=T0, location=where,
                                 caption="  Sunset  ")
    assert (added.day, added.caption, added.location.name, added.uploaded_by) == (2, "Sunset", "Belém Tower", "friend")
    assert f"trips/t1/albumFiles/{added.id}" in db.store and f"trips/t1/albumFiles/{added.id}_t" in db.store
    listed = trip_album.list_photos(db, "t1")
    assert [p.id for p in listed] == [added.id]
    assert "data" not in db.store[f"trips/t1/album/{added.id}"]  # the details apart from the picture
    data, kind = trip_album.load_image(db, "t1", added.id, "thumb")
    assert kind == "image/jpeg" and len(data) < len(_image())


def test_a_day_outside_the_trip_is_left_off():
    db = FakeDb()
    added = trip_album.add_photo(db, _trip(db), _user("owner"), _image(), day=9, taken_at=None, location=None, caption=None)
    assert added.day is None


def test_photos_are_listed_by_day_then_when_taken():
    db = FakeDb()
    trip = _trip(db)
    later = trip_album.add_photo(db, trip, _user("owner"), _image(), day=2, taken_at=T0.replace(hour=18), location=None, caption=None)
    first = trip_album.add_photo(db, trip, _user("owner"), _image(), day=1, taken_at=None, location=None, caption=None)
    morning = trip_album.add_photo(db, trip, _user("owner"), _image(), day=2, taken_at=T0.replace(hour=9), location=None, caption=None)
    undated = trip_album.add_photo(db, trip, _user("owner"), _image(), day=None, taken_at=None, location=None, caption=None)
    assert [p.id for p in trip_album.list_photos(db, "t1")] == [first.id, morning.id, later.id, undated.id]


def test_only_the_people_on_the_trip_can_add(monkeypatch):
    db = FakeDb()
    with pytest.raises(NotAMember):
        trip_album.add_photo(db, _trip(db, public=True), _user("stranger"), _image(), day=None, taken_at=None,
                             location=None, caption=None)
    assert not any("/album" in p for p in db.store)


def test_a_full_album_takes_no_more(monkeypatch):
    db = FakeDb()
    monkeypatch.setattr(trip_album, "MAX_PHOTOS", 1)
    trip = _trip(db)
    trip_album.add_photo(db, trip, _user("owner"), _image(), day=None, taken_at=None, location=None, caption=None)
    with pytest.raises(AlbumFull):
        trip_album.add_photo(db, trip, _user("owner"), _image(), day=None, taken_at=None, location=None, caption=None)


def test_whoever_added_it_or_the_owner_removes_a_photo():
    db = FakeDb()
    trip = _trip(db)
    owners = trip_album.add_photo(db, trip, _user("owner"), _image(), day=None, taken_at=None, location=None, caption=None)
    with pytest.raises(AlbumPhotoNotYours):
        trip_album.remove_photo(db, trip, _user("friend"), owners.id)
    friends = trip_album.add_photo(db, trip, _user("friend"), _image(), day=None, taken_at=None, location=None, caption=None)
    trip_album.remove_photo(db, trip, _user("owner"), friends.id)  # the owner may
    trip_album.remove_photo(db, trip, _user("owner"), owners.id)
    assert not any("/album" in p for p in db.store)  # details, photo and thumbnail all gone


# --- Through the API ---

def _client(db: FakeDb, uid: str) -> TestClient:
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[optional_profile] = lambda: _user(uid)
    app.dependency_overrides[require_profile] = lambda: _user(uid)
    return TestClient(app)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def test_a_member_uploads_lists_and_views_a_photo():
    db = FakeDb()
    _trip(db)
    client = _client(db, "friend")
    res = client.post("/trips/t1/album", files={"photo": ("x.jpg", _image(), "image/jpeg")},
                      data={"day": "1", "takenAt": "2026-06-01T09:30:00", "caption": "Tram 28",
                            "location": json.dumps({"name": "Alfama", "lat": 38.71, "lng": -9.13})})
    assert res.status_code == 201, res.text
    photo = res.json()
    assert (photo["day"], photo["caption"], photo["location"]["name"]) == (1, "Tram 28", "Alfama")
    listed = client.get("/trips/t1/album").json()
    assert [p["id"] for p in listed["photos"]] == [photo["id"]] and listed["remaining"] == trip_album.MAX_PHOTOS - 1
    image = client.get(f"/trips/t1/album/{photo['id']}/image?size=thumb")
    assert image.status_code == 200 and image.headers["content-type"] == "image/jpeg"
    assert image.headers["Cache-Control"].startswith("private")  # never kept by a shared cache


def test_a_renamed_file_is_refused_whatever_it_claims_to_be():
    db = FakeDb()
    _trip(db)
    res = _client(db, "owner").post("/trips/t1/album", files={"photo": ("photo.jpg", b"%PDF-1.7 nope", "image/jpeg")})
    assert res.status_code == 415
    assert not any("/album" in p for p in db.store)


def test_someone_not_on_the_trip_sees_nothing():
    db = FakeDb()
    _trip(db, public=True)  # even a public trip's album is its members' own
    owner = _client(db, "owner")
    photo = owner.post("/trips/t1/album", files={"photo": ("x.png", _image("PNG"), "image/png")}).json()
    stranger = _client(db, "stranger")
    assert stranger.get("/trips/t1/album").status_code == 403
    assert stranger.get(f"/trips/t1/album/{photo['id']}/image").status_code == 403
    assert stranger.delete(f"/trips/t1/album/{photo['id']}").status_code == 403


def test_a_location_that_cant_be_read_is_refused():
    db = FakeDb()
    _trip(db)
    res = _client(db, "owner").post("/trips/t1/album", files={"photo": ("x.jpg", _image(), "image/jpeg")},
                                    data={"location": "{not json"})
    assert res.status_code == 422 and res.json()["error"]["code"] == "ALBUM_LOCATION_INVALID"


def test_photos_are_added_once_the_trips_planning_is_finished():
    from app.errors import TripNotFinished

    db = FakeDb()
    with pytest.raises(TripNotFinished):
        trip_album.add_photo(db, _trip(db, finished=False), _user("owner"), _image(), day=None, taken_at=None,
                             location=None, caption=None)
    res = _client(db, "owner").post("/trips/t1/album", files={"photo": ("x.jpg", _image(), "image/jpeg")})
    assert res.status_code == 409 and res.json()["error"]["code"] == "TRIP_NOT_FINISHED"

