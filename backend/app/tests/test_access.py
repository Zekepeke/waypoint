"""require_trip_role / check_trip_role: who may do what on a trip (Story 12)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Optional
from unittest.mock import MagicMock

import pytest
from fastapi.testclient import TestClient

from app import dependencies
from app.errors import NotAMember, OwnerOnly
from app.firebase import get_db
from app.main import app
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services.access import check_trip_role

NOW = datetime(2026, 10, 1, tzinfo=timezone.utc)


def user(uid: str) -> UserOut:
    return UserOut(uid=uid, username=uid.replace("-", "_"), email=f"{uid}@example.com", auth_provider="password",
                   created_at=NOW)


def trip(*, public: bool = False, visibility: str = "private", shared: tuple[str, ...] = ()) -> TripOut:
    return TripOut.model_validate({
        "id": "trip-1", "name": "BCN", "tripType": "destination", "startDate": "2026-11-02", "endDate": "2026-11-03",
        "isRoundTrip": False, "visibility": visibility, "isPublic": public, "sharedUserIds": list(shared), "destinationSummary": "Barcelona",
        "preferences": {"budget": 1000},
        "tripMembers": {"owner": {"role": "owner", "joinedAt": NOW}, "editor": {"role": "editor", "joinedAt": NOW}},
        "createdAt": NOW, "updatedAt": NOW,
    })


# (caller uid, trip, role asked for) -> None when allowed, else the error class
CASES: list[tuple[str, dict, str, Optional[type[Exception]]]] = [
    ("owner", {}, "viewer", None),
    ("owner", {}, "member", None),
    ("owner", {}, "editor", None),
    ("owner", {}, "owner", None),
    ("editor", {}, "viewer", None),
    ("editor", {}, "member", None),
    ("editor", {}, "editor", None),
    ("editor", {}, "owner", OwnerOnly),
    ("stranger", {}, "viewer", NotAMember),
    ("stranger", {}, "member", NotAMember),
    ("stranger", {}, "editor", NotAMember),
    ("stranger", {}, "owner", NotAMember),
    ("stranger", {"public": True}, "viewer", None),
    ("stranger", {"visibility": "link"}, "viewer", None),
    ("stranger", {"public": True}, "member", NotAMember),
    ("stranger", {"public": True}, "editor", NotAMember),
    ("legacy", {"shared": ("legacy",)}, "viewer", None),
    ("legacy", {"shared": ("legacy",)}, "member", NotAMember),
    ("legacy", {"shared": ("legacy",)}, "editor", NotAMember),
    ("guest", {"public": True}, "viewer", None),
    ("guest", {}, "viewer", NotAMember),
]


@pytest.mark.parametrize("uid,trip_kwargs,role,error", CASES)
def test_role_matrix(uid, trip_kwargs, role, error):
    if error is None:
        check_trip_role(trip(**trip_kwargs), user(uid), role)
    else:
        with pytest.raises(error):
            check_trip_role(trip(**trip_kwargs), user(uid), role)


@pytest.fixture
def as_caller(monkeypatch):
    """Call the real routes as `uid`, on a trip owned by "owner" with "editor" as an editor."""
    state = {"trip": trip()}
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: state["trip"])
    app.dependency_overrides[get_db] = lambda: MagicMock()

    def call(uid: str, method: str, path: str, **kwargs):
        override = (lambda: user(uid))
        app.dependency_overrides[dependencies.require_profile] = override
        app.dependency_overrides[dependencies.optional_profile] = override
        return getattr(TestClient(app), method)(path, **kwargs)

    yield call
    app.dependency_overrides.clear()


@pytest.mark.parametrize("method,path,body,allowed", [
    ("post", "/trips/trip-1/generate", None, {"owner", "editor"}),
    ("get", "/trips/trip-1/recommendations", None, {"owner", "editor"}),
    ("put", "/trips/trip-1/budget", {"budget": 900}, {"owner", "editor"}),
    ("put", "/trips/trip-1/name", {"name": "New"}, {"owner", "editor"}),
    ("delete", "/trips/trip-1", None, {"owner"}),
    ("post", "/trips/trip-1/invites", {"uid": "someone"}, {"owner"}),
    ("get", "/trips/trip-1/members", None, {"owner", "editor"}),
])
def test_strangers_are_turned_away_before_anything_happens(as_caller, method, path, body, allowed):
    """The gap this closes: generate and recommendations used to take any signed-in user."""
    res = as_caller("stranger", method, path, **({"json": body} if body else {}))
    assert res.status_code == 403 and res.json()["error"]["code"] == "not_a_member"


def test_editors_cant_do_owner_things(as_caller):
    for method, path, body in [("delete", "/trips/trip-1", None), ("post", "/trips/trip-1/invites", {"uid": "x"})]:
        res = as_caller("editor", method, path, **({"json": body} if body else {}))
        assert res.status_code == 403 and res.json()["error"]["code"] == "owner_only"


def test_a_missing_trip_is_404_for_everyone(monkeypatch, as_caller):
    monkeypatch.setattr("app.repositories.trips.get_trip", lambda db, trip_id: None)
    for method, path in [("get", "/trips/nope"), ("delete", "/trips/nope"), ("post", "/trips/nope/generate"),
                         ("get", "/trips/nope/plan")]:
        res = as_caller("stranger", method, path)
        assert res.status_code == 404 and res.json()["error"]["code"] == "TRIP_NOT_FOUND", path
