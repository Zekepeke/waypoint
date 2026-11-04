"""firestore.rules, checked against the Firestore emulator with the REST API (Story 12).

Browsers may read a trip's live/state and presence docs if they are on the trip, and write only their own presence
doc. Everything else, the trip doc included, is closed to them. The backend (Admin SDK) is not subject to rules.

Runs with the rest of the backend suite on the emulator, which loads firestore.rules through firebase.json:
    firebase emulators:exec --only firestore "cd backend && .venv/bin/python -m pytest -q app/tests/test_firestore_rules.py"
"""

from __future__ import annotations

import base64
import json
import os
import uuid
from typing import Any, Optional

import httpx
import pytest

PROJECT = "demo-waypoint"
LASTSEEN = {"timestampValue": "2026-11-01T12:00:00Z"}


def _b64(data: dict[str, Any]) -> str:
    return base64.urlsafe_b64encode(json.dumps(data).encode()).rstrip(b"=").decode()


def _token(uid: str) -> str:
    """The unsigned ID token the emulator accepts as 'signed in as uid'."""
    return f"{_b64({'alg': 'none', 'typ': 'JWT'})}.{_b64({'user_id': uid, 'sub': uid, 'aud': PROJECT})}."


class Rules:
    """A trip with alice and bob on it, and mallory outside; every request is made as one of them (or nobody)."""

    def __init__(self, host: str) -> None:
        self.base = f"http://{host}/v1/projects/{PROJECT}/databases/(default)/documents"
        self.trip = f"rules-{uuid.uuid4().hex[:10]}"
        self._seed(f"trips/{self.trip}", {
            "memberIds": {"arrayValue": {"values": [{"stringValue": "alice"}, {"stringValue": "bob"}]}},
            "name": {"stringValue": "Rome"},
        })
        self._seed(f"trips/{self.trip}/live/state", {"version": {"integerValue": "3"}})
        self._seed(f"trips/{self.trip}/personalPlans/alice_2026-11-02", {
            "uid": {"stringValue": "alice"}, "dayId": {"stringValue": "2026-11-02"}})
        self._seed(f"users/alice", {"username": {"stringValue": "alice"}})

    def _seed(self, path: str, fields: dict[str, Any]) -> None:
        """The emulator lets 'Bearer owner' past the rules, like the Admin SDK."""
        res = httpx.patch(f"{self.base}/{path}", json={"fields": fields}, headers={"Authorization": "Bearer owner"})
        res.raise_for_status()

    def call(self, method: str, path: str, uid: Optional[str], fields: Optional[dict[str, Any]] = None) -> int:
        headers = {"Authorization": f"Bearer {_token(uid)}"} if uid else {}
        res = httpx.request(method, f"{self.base}/{path.replace('{t}', self.trip)}", headers=headers,
                            json={"fields": fields} if fields is not None else None)
        return res.status_code


@pytest.fixture
def rules() -> Rules:
    host = os.environ.get("FIRESTORE_EMULATOR_HOST")
    if not host:
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (run under firebase emulators:exec --only firestore)")
    return Rules(host)


ALLOWED, DENIED = 200, 403
LIVE = "trips/{t}/live/state"
PRESENCE = "trips/{t}/presence"
PLAN = "trips/{t}/personalPlans/alice_2026-11-02"


@pytest.mark.parametrize("method,path,uid,fields,expected", [
    # live/state: members read, nobody writes
    ("GET", LIVE, "alice", None, ALLOWED),
    ("GET", LIVE, "bob", None, ALLOWED),
    ("GET", LIVE, "mallory", None, DENIED),
    ("GET", LIVE, None, None, DENIED),
    ("PATCH", LIVE, "alice", {"version": {"integerValue": "99"}}, DENIED),
    # a trip that doesn't exist has no members
    ("GET", "trips/no-such-trip/live/state", "alice", None, DENIED),
    # the trip doc and the other collections are closed to browsers
    ("GET", "trips/{t}", "alice", None, DENIED),
    ("PATCH", "trips/{t}", "alice", {"name": {"stringValue": "Mine"}}, DENIED),
    ("GET", "users/alice", "alice", None, DENIED),
    ("GET", "invites/anything", "alice", None, DENIED),
    ("GET", "usernames/alice", "alice", None, DENIED),
    # personal plans (Story 14): the API only. Not even the plan's own member, or another member, can touch them
    ("GET", PLAN, "alice", None, DENIED),
    ("GET", PLAN, "bob", None, DENIED),
    ("GET", PLAN, None, None, DENIED),
    ("GET", "trips/{t}/personalPlans", "alice", None, DENIED),
    ("PATCH", PLAN, "alice", {"uid": {"stringValue": "alice"}}, DENIED),
    ("PATCH", "trips/{t}/personalPlans/bob_2026-11-02", "bob", {"uid": {"stringValue": "bob"}}, DENIED),
    ("DELETE", PLAN, "alice", None, DENIED),
    # presence: members write their own doc, only lastSeen
    ("PATCH", f"{PRESENCE}/alice", "alice", {"lastSeen": LASTSEEN}, ALLOWED),
    ("PATCH", f"{PRESENCE}/bob", "alice", {"lastSeen": LASTSEEN}, DENIED),
    ("PATCH", f"{PRESENCE}/mallory", "mallory", {"lastSeen": LASTSEEN}, DENIED),
    ("PATCH", f"{PRESENCE}/alice", "alice", {"lastSeen": LASTSEEN, "extra": {"stringValue": "x"}}, DENIED),
    ("PATCH", f"{PRESENCE}/alice", "alice", {"lastSeen": {"stringValue": "now"}}, DENIED),
    ("PATCH", f"{PRESENCE}/alice", None, {"lastSeen": LASTSEEN}, DENIED),
    ("DELETE", f"{PRESENCE}/bob", "alice", None, DENIED),
    ("DELETE", f"{PRESENCE}/alice", "alice", None, ALLOWED),
])
def test_rules(rules, method, path, uid, fields, expected):
    assert rules.call(method, path, uid, fields) == expected


def test_members_read_each_others_presence_and_strangers_dont(rules):
    assert rules.call("PATCH", f"{PRESENCE}/alice", "alice", {"lastSeen": LASTSEEN}) == ALLOWED
    assert rules.call("GET", f"{PRESENCE}/alice", "bob") == ALLOWED
    assert rules.call("GET", f"{PRESENCE}/alice", "mallory") == DENIED
    assert rules.call("GET", f"{PRESENCE}/alice", None) == DENIED
