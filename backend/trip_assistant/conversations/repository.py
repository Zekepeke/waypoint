"""Storage for assistant conversations:

  trips/{tripId}/conversations/{conversationId}             ownerUid, title, createdAt, updatedAt, messageCount, ...
  trips/{tripId}/conversations/{conversationId}/messages/{id}   seq, role, content, toolCalls, ..., createdAt

Messages are numbered by a dense `seq` taken from the conversation's messageCount inside one transaction, so a
turn's messages (the question, any tool calls and results, the answer) land together and in order. The seq of each
turn's question is kept in the conversation's turnStarts, so a prompt can replay history from a turn boundary. Deleting the
trip deletes its conversations with it (trips are removed with recursive_delete).

The conversation doc also keeps a copy of its last RECENT_TURNS turns' messages (`recent`, written in the same
transaction as the messages, so it always matches them). Firestore bills a read per document, and every question
replays the last few turns (and, every few turns, the ones before them for the summary): read from `recent`, that's
the conversation doc the question reads anyway instead of 8-30 message documents. Older messages, and conversations
started before `recent` existed, are read from the messages as before. `recent` is zlib-compressed JSON in one bytes
field, like the plan's place pool: one index entry, not one per field of every message. The conversation list
doesn't read it (it selects its fields).
"""

from __future__ import annotations

import json
import threading
import uuid
import zlib
from collections.abc import Sequence
from datetime import datetime, timezone
from typing import Optional, Protocol

from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import ConversationNotFound
from app.repositories.trips import TRIPS
from trip_assistant.conversations.models import Conversation, NewMessage, StoredMessage

CONVERSATIONS = "conversations"
MESSAGES = "messages"


class ConversationStore(Protocol):
    def create(self, trip_id: str, owner_uid: str, title: str = "") -> Conversation: ...

    def list_for_owner(self, trip_id: str, owner_uid: str) -> list[Conversation]:
        """The owner's conversations on this trip, most recently updated first."""
        ...

    def get(self, trip_id: str, conversation_id: str) -> Optional[Conversation]: ...

    def rename(self, trip_id: str, conversation_id: str, title: str) -> Conversation: ...

    def delete(self, trip_id: str, conversation_id: str) -> None: ...

    def list_messages(self, trip_id: str, conversation_id: str, *, from_seq: int = 0) -> list[StoredMessage]:
        """Messages in seq order, starting at `from_seq`."""
        ...

    def append_turn(
        self, trip_id: str, conversation_id: str, messages: Sequence[NewMessage], *, title_if_empty: str = ""
    ) -> list[StoredMessage]:
        """Save one turn (its question first) together. Raises ConversationNotFound if the conversation is gone."""
        ...

    def update_summary(self, trip_id: str, conversation_id: str, summary: str, through_turn: int) -> None:
        """The summary of every turn before `through_turn`."""
        ...


def _check_turn(messages: Sequence[NewMessage]) -> None:
    if not messages or messages[0].role != "user":
        raise ValueError("A turn starts with the traveler's question")


def _now() -> datetime:
    return datetime.now(timezone.utc)


def _message_doc(message: NewMessage, seq: int, created_at: datetime) -> dict[str, object]:
    return {**message.model_dump(by_alias=True), "seq": seq, "createdAt": created_at}


# What the conversation list shows (ConversationOut), read without the rest of each document.
_LIST_FIELDS = ["ownerUid", "title", "createdAt", "updatedAt", "messageCount", "turnStarts"]

# Turns kept in the conversation doc's `recent`: the prompt's window (4-7 turns, prompts/builder.py) and the 4 turns it
# last moved past (which the summary is refreshed from), with room to spare.
RECENT_TURNS = 12
# A tool's result can be long: past this (compressed) the oldest turns are dropped from `recent` (they're still read
# from the messages), so the doc stays far under Firestore's 1 MiB limit.
_RECENT_MAX_BYTES = 300_000


def _pack_recent(messages: list[dict[str, object]]) -> bytes:
    return zlib.compress(json.dumps(messages, separators=(",", ":"), ensure_ascii=False, default=_iso).encode(), 6)


def _unpack_recent(raw: object) -> list[dict[str, object]]:
    if not isinstance(raw, (bytes, bytearray)) or not raw:
        return []
    return list(json.loads(zlib.decompress(bytes(raw))))


def _iso(value: object) -> str:
    if isinstance(value, datetime):
        return value.isoformat()
    raise TypeError(f"Can't store {type(value).__name__} in a conversation's recent messages")


def _recent_after(recent: list[dict[str, object]], new: list[dict[str, object]], turn_starts: list[int]) -> bytes:
    """The conversation's `recent` once a turn's messages `new` are added: its last RECENT_TURNS turns, fewer if they
    don't fit. Always ends with the newest messages and holds consecutive seqs."""
    merged = [*recent, *new]
    for start in turn_starts[-RECENT_TURNS:]:
        packed = _pack_recent([m for m in merged if int(m["seq"]) >= start])  # type: ignore[call-overload]
        if len(packed) <= _RECENT_MAX_BYTES:
            return packed
    return b""  # even the newest turn alone is too long: nothing kept, so every read goes to the messages


class FirestoreConversationStore:
    """Made per request (api/dependencies.py), so what it remembers of a conversation doc it read lasts one request."""

    def __init__(self, db: FirestoreClient) -> None:
        self._db = db
        # (tripId, conversationId) -> the conversation doc as read by get(), for list_messages to use its `recent`.
        self._read: dict[tuple[str, str], dict[str, object]] = {}

    def _conversations(self, trip_id: str) -> firestore.CollectionReference:
        return self._db.collection(TRIPS).document(trip_id).collection(CONVERSATIONS)

    @staticmethod
    def _parse(trip_id: str, snap: firestore.DocumentSnapshot) -> Conversation:
        return Conversation.model_validate({**(snap.to_dict() or {}), "id": snap.id, "tripId": trip_id})

    def create(self, trip_id: str, owner_uid: str, title: str = "") -> Conversation:
        now = _now()
        ref = self._conversations(trip_id).document()
        doc = {
            "ownerUid": owner_uid,
            "title": title,
            "createdAt": now,
            "updatedAt": now,
            "messageCount": 0,
            "turnStarts": [],
            "summary": None,
            "summaryThroughTurn": 0,
        }
        ref.set(doc)
        return Conversation.model_validate({**doc, "id": ref.id, "tripId": trip_id})

    def list_for_owner(self, trip_id: str, owner_uid: str) -> list[Conversation]:
        # Filter only and sort here: ordering by updatedAt in the query would need a composite index.
        query = (
            self._conversations(trip_id)
            .where(filter=firestore.FieldFilter("ownerUid", "==", owner_uid))
            .select(_LIST_FIELDS)  # not the summary, which only the prompt uses
        )
        conversations = [self._parse(trip_id, snap) for snap in query.stream()]
        return sorted(conversations, key=lambda c: c.updated_at, reverse=True)

    def get(self, trip_id: str, conversation_id: str) -> Optional[Conversation]:
        snap = self._conversations(trip_id).document(conversation_id).get()
        if not snap.exists:
            return None
        self._read[(trip_id, conversation_id)] = snap.to_dict() or {}
        return self._parse(trip_id, snap)

    def rename(self, trip_id: str, conversation_id: str, title: str) -> Conversation:
        ref = self._conversations(trip_id).document(conversation_id)
        if not ref.get().exists:
            raise ConversationNotFound()
        ref.update({"title": title, "updatedAt": _now()})
        return self._parse(trip_id, ref.get())

    def delete(self, trip_id: str, conversation_id: str) -> None:
        self._db.recursive_delete(self._conversations(trip_id).document(conversation_id))

    def update_summary(self, trip_id: str, conversation_id: str, summary: str, through_turn: int) -> None:
        # Not updatedAt: a summary isn't activity, and the list is ordered by it.
        self._conversations(trip_id).document(conversation_id).update(
            {"summary": summary, "summaryThroughTurn": through_turn})

    def list_messages(self, trip_id: str, conversation_id: str, *, from_seq: int = 0) -> list[StoredMessage]:
        """From the conversation doc's `recent` as far as it reaches (the doc get() read in this request, else read
        here: one document), and only what's older than that from the messages."""
        conversation_ref = self._conversations(trip_id).document(conversation_id)
        data = self._read.get((trip_id, conversation_id))
        if data is None:
            snap = conversation_ref.get()
            data = (snap.to_dict() or {}) if snap.exists else {}
        recent = _unpack_recent(data.get("recent"))
        count = int(data.get("messageCount") or 0)  # type: ignore[call-overload]
        recent_start = int(recent[0]["seq"]) if recent else count  # type: ignore[call-overload]
        older: list[StoredMessage] = []
        if from_seq < recent_start:
            # A range and an order on the same field need no composite index.
            query = conversation_ref.collection(MESSAGES).where(filter=firestore.FieldFilter("seq", ">=", from_seq))
            if recent:
                query = query.where(filter=firestore.FieldFilter("seq", "<", recent_start))
            older = [StoredMessage.model_validate({**(snap.to_dict() or {}), "id": snap.id})
                     for snap in query.order_by("seq").stream()]
            if not recent:
                return older
        return [*older, *(StoredMessage.model_validate(m) for m in recent if int(m["seq"]) >= from_seq)]  # type: ignore[call-overload]

    def append_turn(
        self, trip_id: str, conversation_id: str, messages: Sequence[NewMessage], *, title_if_empty: str = ""
    ) -> list[StoredMessage]:
        _check_turn(messages)
        conversation_ref = self._conversations(trip_id).document(conversation_id)
        transaction = self._db.transaction()

        @firestore.transactional
        def append(tx: firestore.Transaction) -> list[StoredMessage]:
            snap = conversation_ref.get(transaction=tx)
            if not snap.exists:
                raise ConversationNotFound()
            data = snap.to_dict() or {}
            start = int(data.get("messageCount", 0))
            now = _now()
            saved: list[StoredMessage] = []
            written: list[dict[str, object]] = []
            for offset, message in enumerate(messages):
                ref = conversation_ref.collection(MESSAGES).document()
                doc = _message_doc(message, start + offset, now)
                tx.set(ref, doc)
                saved.append(StoredMessage.model_validate({**doc, "id": ref.id}))
                written.append({**doc, "id": ref.id})
            turn_starts = [*data.get("turnStarts", []), start]
            # `recent` carries on only while it ends right where this turn starts (a conversation from before it
            # existed starts one here).
            recent = _unpack_recent(data.get("recent"))
            if not recent or int(recent[-1]["seq"]) != start - 1:  # type: ignore[call-overload]
                recent = []
            update: dict[str, object] = {
                "messageCount": start + len(messages),
                "updatedAt": now,
                "turnStarts": turn_starts,
                "recent": _recent_after(recent, written, turn_starts),
            }
            if title_if_empty and not data.get("title"):
                update["title"] = title_if_empty
            tx.update(conversation_ref, update)
            return saved

        return append(transaction)


class InMemoryConversationStore:
    """The same behaviour without Firestore: for tests and offline evals."""

    def __init__(self) -> None:
        self._conversations: dict[tuple[str, str], Conversation] = {}
        self._messages: dict[tuple[str, str], list[StoredMessage]] = {}
        self._lock = threading.Lock()

    def create(self, trip_id: str, owner_uid: str, title: str = "") -> Conversation:
        now = _now()
        conversation = Conversation(
            id=uuid.uuid4().hex, trip_id=trip_id, owner_uid=owner_uid, title=title, created_at=now, updated_at=now
        )
        with self._lock:
            self._conversations[(trip_id, conversation.id)] = conversation
            self._messages[(trip_id, conversation.id)] = []
        return conversation.model_copy()

    def list_for_owner(self, trip_id: str, owner_uid: str) -> list[Conversation]:
        with self._lock:
            mine = [c.model_copy() for (t, _), c in self._conversations.items() if t == trip_id and c.owner_uid == owner_uid]
        return sorted(mine, key=lambda c: c.updated_at, reverse=True)

    def get(self, trip_id: str, conversation_id: str) -> Optional[Conversation]:
        with self._lock:
            conversation = self._conversations.get((trip_id, conversation_id))
        return conversation.model_copy() if conversation else None

    def rename(self, trip_id: str, conversation_id: str, title: str) -> Conversation:
        with self._lock:
            conversation = self._conversations.get((trip_id, conversation_id))
            if conversation is None:
                raise ConversationNotFound()
            conversation.title = title
            conversation.updated_at = _now()
            return conversation.model_copy()

    def delete(self, trip_id: str, conversation_id: str) -> None:
        with self._lock:
            self._conversations.pop((trip_id, conversation_id), None)
            self._messages.pop((trip_id, conversation_id), None)

    def update_summary(self, trip_id: str, conversation_id: str, summary: str, through_turn: int) -> None:
        with self._lock:
            conversation = self._conversations.get((trip_id, conversation_id))
            if conversation is not None:
                conversation.summary, conversation.summary_through_turn = summary, through_turn

    def list_messages(self, trip_id: str, conversation_id: str, *, from_seq: int = 0) -> list[StoredMessage]:
        with self._lock:
            messages = list(self._messages.get((trip_id, conversation_id), []))
        return [message for message in messages if message.seq >= from_seq]

    def append_turn(
        self, trip_id: str, conversation_id: str, messages: Sequence[NewMessage], *, title_if_empty: str = ""
    ) -> list[StoredMessage]:
        _check_turn(messages)
        with self._lock:
            conversation = self._conversations.get((trip_id, conversation_id))
            if conversation is None:
                raise ConversationNotFound()
            now = _now()
            saved = [
                StoredMessage.model_validate(
                    {**_message_doc(message, conversation.message_count + offset, now), "id": uuid.uuid4().hex}
                )
                for offset, message in enumerate(messages)
            ]
            self._messages[(trip_id, conversation_id)].extend(saved)
            conversation.turn_starts.append(conversation.message_count)
            conversation.message_count += len(messages)
            conversation.updated_at = now
            if title_if_empty and not conversation.title:
                conversation.title = title_if_empty
            return saved
