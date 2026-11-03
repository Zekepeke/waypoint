"""Storage for files shared in the assistant chat, once read:

  trips/{tripId}/chatUploads/{id}    ownerUid, filename, kind, size, createdAt, items, text, pages, note

Only what was read from the file is kept, not the file. Private to the member who shared it, like conversations
(the routes check ownerUid; Firestore rules give clients no access). Deleted with the trip (recursive_delete).
"""

from __future__ import annotations

import threading
from collections.abc import Sequence
from typing import Optional, Protocol

from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore import DocumentReference

from app.repositories.trips import TRIPS
from trip_assistant.attachments.models import Attachment

CHAT_UPLOADS = "chatUploads"


class AttachmentStore(Protocol):
    def create(self, attachment: Attachment) -> None: ...

    def get_many(self, trip_id: str, attachment_ids: Sequence[str]) -> list[Attachment]:
        """The ones that exist, in the order asked."""
        ...


class FirestoreAttachmentStore:
    def __init__(self, db: FirestoreClient) -> None:
        self._db = db

    def _ref(self, trip_id: str, attachment_id: str) -> DocumentReference:
        return self._db.collection(TRIPS).document(trip_id).collection(CHAT_UPLOADS).document(attachment_id)

    def create(self, attachment: Attachment) -> None:
        doc = attachment.model_dump(by_alias=True, mode="json", exclude={"id", "trip_id"})
        doc["createdAt"] = attachment.created_at
        self._ref(attachment.trip_id, attachment.id).set(doc)

    def get_many(self, trip_id: str, attachment_ids: Sequence[str]) -> list[Attachment]:
        if not attachment_ids:
            return []
        snaps = {snap.id: snap for snap in self._db.get_all([self._ref(trip_id, i) for i in attachment_ids])}
        return [Attachment.model_validate({**(snaps[i].to_dict() or {}), "id": i, "tripId": trip_id})
                for i in attachment_ids if i in snaps and snaps[i].exists]


class InMemoryAttachmentStore:
    """The same behaviour without Firestore: for tests and offline evals."""

    def __init__(self) -> None:
        self._attachments: dict[tuple[str, str], Attachment] = {}
        self._lock = threading.Lock()

    def create(self, attachment: Attachment) -> None:
        with self._lock:
            self._attachments[(attachment.trip_id, attachment.id)] = attachment.model_copy(deep=True)

    def get_many(self, trip_id: str, attachment_ids: Sequence[str]) -> list[Attachment]:
        with self._lock:
            found = [self._attachments.get((trip_id, i)) for i in attachment_ids]
        return [a.model_copy(deep=True) for a in found if a is not None]

    def get(self, trip_id: str, attachment_id: str) -> Optional[Attachment]:
        found = self.get_many(trip_id, [attachment_id])
        return found[0] if found else None
