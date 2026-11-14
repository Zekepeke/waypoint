"""Finishing a trip's planning (PUT /trips/{tripId}/finished): from then on its people see the trip and its shared
photo album; its owner can take it back to planning."""

from __future__ import annotations

from typing import Any

import pytest

from app.repositories import trip_versions
from app.tests.test_trip_album import FakeDb, _client, _trip


@pytest.fixture
def db(monkeypatch) -> FakeDb:
    db = FakeDb()
    _trip(db, finished=False)
    applied: list[dict[str, Any]] = []

    def mutate(_db, trip_id, expected, updated_by, apply):  # type: ignore[no-untyped-def]
        fields = apply(None, None, db.store[f"trips/{trip_id}"])
        applied.append({"expected": expected, "by": updated_by, **fields})
        db.store[f"trips/{trip_id}"].update(fields)
        return expected + 1

    monkeypatch.setattr(trip_versions, "mutate_trip", mutate)
    db.applied = applied  # type: ignore[attr-defined]
    return db


@pytest.fixture(autouse=True)
def _clear_overrides():
    from app.dependencies import get_db, optional_profile, require_profile
    from app.main import app

    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def test_an_editor_or_the_owner_finishes_the_planning(db):
    # The trip's "friend" is a viewer: make them an editor for this.
    db.store["trips/t1"]["tripMembers"]["friend"]["role"] = "editor"
    res = _client(db, "friend").put("/trips/t1/finished?expectedVersion=3", json={"finished": True})
    assert res.status_code == 200, res.text
    assert res.json()["finishedAt"] is not None
    assert db.applied[0]["expected"] == 3 and db.applied[0]["finishedBy"] == "friend"  # a versioned edit


def test_a_viewer_cant_finish_it(db):
    res = _client(db, "friend").put("/trips/t1/finished?expectedVersion=0", json={"finished": True})
    assert res.status_code == 403
    assert db.store["trips/t1"].get("finishedAt") is None


def test_only_the_owner_takes_it_back_to_planning(db):
    db.store["trips/t1"]["tripMembers"]["friend"]["role"] = "editor"
    _client(db, "owner").put("/trips/t1/finished?expectedVersion=0", json={"finished": True})
    refused = _client(db, "friend").put("/trips/t1/finished?expectedVersion=1", json={"finished": False})
    assert refused.status_code == 403
    res = _client(db, "owner").put("/trips/t1/finished?expectedVersion=1", json={"finished": False})
    assert res.status_code == 200 and res.json()["finishedAt"] is None
