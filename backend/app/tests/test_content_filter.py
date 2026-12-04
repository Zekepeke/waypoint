"""Basic content filtering of usernames and trip names (app/services/content_filter.py): the obvious profanity and
slurs are refused, disguised or not, and ordinary words and places that contain them aren't."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_db, verify_token, verify_token_checked
from app.main import app
from app.services.content_filter import _decode, is_allowed
from app.tests.conftest import make_user
from app.tests.test_trip_album import FakeDb, _client, _trip


# What must be refused, ROT13-encoded as the filter's own lists are (decoded as the tests run): the plain words,
# disguised (spaced, dotted, stretched, accented, digits for letters) and run together as usernames.
_BLOCKED_ENCODED = (
    "shpx", "Shpx guvf gevc", "S H P X gevc", "s.h.p.x", "shhhhpx", "Süpx", "fu1g fubj", "Ohyyfu!g gbhe",
    "fuvggl gevc", "n55ubyr", "ergneqrq ebnq gevc", "nffrf", "zbgureshpxre", "kkshpxkk", "ovgpu_cyrnfr",
    "ovt_juber",
)


@pytest.mark.parametrize("text", [_decode(t) for t in _BLOCKED_ENCODED])
def test_the_obvious_is_refused_however_its_disguised(text):
    assert not is_allowed(text)


@pytest.mark.parametrize("text", [
    "Class trip", "Massachusetts", "Scunthorpe weekend", "Shiitake hunting", "Ashita in Tokyo", "Therapist retreat",
    "Fire retardant tour", "Grape harvest", "Moby Dick tour", "Magna cum laude trip", "Coon Rapids", "Penistone",
    "Dickens London", "Niger river", "Sussex", "Essex", "Passau", "Assisi and Florence", "Rabbit Chase",
    "Paris 2024", "Top 5 hits", "U.S.A. road trip", "Bass fishing", "Prickly pear", "Hitchhike", "Cape Cod",
    "traveler_123", "dylan_w",
])
def test_ordinary_words_and_places_go_through(text):
    assert is_allowed(text)


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    app.dependency_overrides.clear()


def test_a_trip_name_that_isnt_allowed_is_refused_on_the_name_field():
    db = FakeDb()
    _trip(db)
    res = _client(db, "owner").put("/trips/t1/name?expectedVersion=0", json={"name": _decode("Fu1g fubj jrrxraq")})
    assert res.status_code == 422
    assert res.json()["error"] == {"code": "CONTENT_NOT_ALLOWED", "field": "name",
                                   "message": "That trip name isn't allowed. Choose a different one."}
    assert db.store["trips/t1"]["name"] == "Lisbon"


def test_creating_a_trip_with_a_name_that_isnt_allowed_is_refused():
    db = FakeDb()
    res = _client(db, "owner").post("/trips", json={
        "name": _decode("S.H.P.X. Irtnf"), "tripType": "destination", "startDate": "2026-08-01", "endDate": "2026-08-03",
        "primaryDestination": "Las Vegas", "preferences": {"budget": 1000}})
    assert res.status_code == 422
    assert (res.json()["error"]["code"], res.json()["error"]["field"]) == ("CONTENT_NOT_ALLOWED", "name")


def test_a_username_that_isnt_allowed_is_refused_wherever_its_given():
    app.dependency_overrides[get_db] = lambda: FakeDb()
    client = TestClient(app)
    res = client.get(f"/usernames/{_decode('kkshpxkk')}/available")  # the sign-up and profile pages check it first
    assert res.status_code == 422
    assert res.json()["error"] == {"code": "CONTENT_NOT_ALLOWED", "field": "username",
                                   "message": "That username isn't allowed. Choose a different one."}
    app.dependency_overrides[verify_token] = lambda: make_user("owner")
    app.dependency_overrides[verify_token_checked] = lambda: make_user("owner")
    for path, method in (("/user/me", "patch"), ("/user", "post")):  # changing it, and signing up with it
        res = getattr(client, method)(path, json={"username": _decode("ovt_juber")})
        assert (res.status_code, res.json()["error"]["code"]) == (422, "CONTENT_NOT_ALLOWED"), path
    # A username in the right shape but not allowed is told apart from one in the wrong shape.
    assert TestClient(app).get("/usernames/ab/available").json()["error"]["code"] == "INVALID_USERNAME"
