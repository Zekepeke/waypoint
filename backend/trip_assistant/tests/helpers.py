"""Builders shared by the assistant tests."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Literal, Optional

from fastapi.testclient import TestClient

from app.schemas.trips import PlaceItem, TripMember, TripOut, TripPreferencesOut
from app.schemas.users import UserOut
from trip_assistant.attachments.repository import InMemoryAttachmentStore
from trip_assistant.changes.repository import InMemoryChangeStore
from trip_assistant.conversations.repository import InMemoryConversationStore
from trip_assistant.llm.fake import ScriptedJSONCompleter, ScriptedLLMClient

Role = Literal["owner", "editor", "viewer"]

TRIP_ID = "trip-1"
OWNER = "owner-1"
EDITOR = "editor-1"
VIEWER = "viewer-1"
OUTSIDER = "outsider-1"


def make_profile(uid: str) -> UserOut:
    return UserOut(
        uid=uid,
        username=uid.replace("-", "_"),
        email=f"{uid}@example.com",
        auth_provider="password",
        photo_url=None,
        created_at=datetime.now(timezone.utc),
    )


def make_trip(trip_id: str = TRIP_ID, members: Optional[dict[str, Role]] = None) -> TripOut:
    roles: dict[str, Role] = members if members is not None else {OWNER: "owner", EDITOR: "editor"}
    now = datetime.now(timezone.utc)
    return TripOut(
        id=trip_id,
        name="Paris Long Weekend",
        trip_type="destination",
        start_date=date(2026, 11, 6),
        end_date=date(2026, 11, 8),
        is_round_trip=False,
        visibility="private",
        destination_summary="Paris, France",
        primary_destination="Paris, France",
        stops=[PlaceItem(place_id="place-paris", name="Paris, France")],
        preferences=TripPreferencesOut(budget=1500, pace="moderate"),
        trip_members={uid: TripMember(role=role, joined_at=now, username=uid.replace("-", "_"))
                      for uid, role in roles.items()},
        created_at=now,
        updated_at=now,
    )


@dataclass
class Harness:
    client: TestClient
    store: InMemoryConversationStore
    llm: ScriptedLLMClient
    trips: dict[str, TripOut]
    changes: InMemoryChangeStore = field(default_factory=InMemoryChangeStore)
    attachments: InMemoryAttachmentStore = field(default_factory=InMemoryAttachmentStore)
    reader: ScriptedJSONCompleter = field(default_factory=ScriptedJSONCompleter)  # reads shared images and PDFs
    # The settings changes applied (as the trip writer got them), and an error the next one should raise instead.
    trip_writes: list[object] = field(default_factory=list)
    trip_write_error: Optional[Exception] = None
    _current: dict[str, str] = field(default_factory=lambda: {"uid": OWNER})

    def as_user(self, uid: str) -> None:
        self._current["uid"] = uid

    def url(self, path: str = "", trip_id: str = TRIP_ID) -> str:
        return f"/trips/{trip_id}/assistant/conversations{path}"

    def change_url(self, change_id: str, action: str, trip_id: str = TRIP_ID) -> str:
        return f"/trips/{trip_id}/assistant/changes/{change_id}/{action}"

    def attachment_url(self, trip_id: str = TRIP_ID) -> str:
        return f"/trips/{trip_id}/assistant/attachments"


def parse_sse(body: str) -> list[tuple[str, dict[str, object]]]:
    """The (event, data) pairs of a text/event-stream body."""
    events: list[tuple[str, dict[str, object]]] = []
    for frame in body.split("\n\n"):
        if not frame.strip():
            continue
        name, data = "", ""
        for line in frame.splitlines():
            if line.startswith("event: "):
                name = line[len("event: "):]
            elif line.startswith("data: "):
                data += line[len("data: "):]
        events.append((name, json.loads(data)))
    return events


def event_names(events: list[tuple[str, dict[str, object]]]) -> list[str]:
    return [name for name, _ in events]

