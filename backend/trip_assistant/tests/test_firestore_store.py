"""The Firestore conversation store against the emulator (skipped unless FIRESTORE_EMULATOR_HOST is set:
firebase emulators:start --only firestore)."""

import base64
import os
import uuid
from collections.abc import Iterator

import pytest
from google.auth.credentials import AnonymousCredentials
from google.cloud import firestore

from app.errors import ConversationNotFound
from trip_assistant.conversations.models import NewMessage, StoredToolCall
from trip_assistant.conversations.repository import FirestoreConversationStore


@pytest.fixture
def store() -> Iterator[FirestoreConversationStore]:
    if not os.environ.get("FIRESTORE_EMULATOR_HOST"):
        pytest.skip("FIRESTORE_EMULATOR_HOST not set (start the Firestore emulator)")
    yield FirestoreConversationStore(firestore.Client(project="demo-waypoint", credentials=AnonymousCredentials()))


@pytest.fixture
def trip_id() -> str:
    return "trip-" + uuid.uuid4().hex[:10]


def test_turns_are_saved_in_order_with_their_tool_traffic(store: FirestoreConversationStore, trip_id: str) -> None:
    conversation = store.create(trip_id, "owner-1")
    store.append_turn(
        trip_id,
        conversation.id,
        [
            NewMessage(role="user", content="What's first on day 3?"),
            NewMessage(role="assistant", tool_calls=[StoredToolCall(id="c1", name="get_day", arguments='{"day":3}')]),
            NewMessage(role="tool", content='{"day":3}', tool_call_id="c1", name="get_day"),
            NewMessage(role="assistant", content="The Louvre at 09:00."),
        ],
        title_if_empty="What's first on day 3?",
    )
    store.append_turn(
        trip_id,
        conversation.id,
        [NewMessage(role="user", content="And day 4?"), NewMessage(role="assistant", content="Orsay.")],
        title_if_empty="And day 4?",
    )

    messages = store.list_messages(trip_id, conversation.id)
    assert [(m.seq, m.role) for m in messages] == [
        (0, "user"), (1, "assistant"), (2, "tool"), (3, "assistant"), (4, "user"), (5, "assistant"),
    ]
    assert messages[1].tool_calls[0].arguments == '{"day":3}'
    assert [m.content for m in store.list_messages(trip_id, conversation.id, from_seq=4)] == ["And day 4?", "Orsay."]
    saved = store.get(trip_id, conversation.id)
    assert saved is not None
    assert (saved.title, saved.message_count, saved.turn_starts) == ("What's first on day 3?", 6, [0, 4])


def test_list_is_per_owner_and_newest_first(store: FirestoreConversationStore, trip_id: str) -> None:
    older = store.create(trip_id, "owner-1", "older")
    newer = store.create(trip_id, "owner-1", "newer")
    store.create(trip_id, "editor-1", "theirs")
    store.rename(trip_id, newer.id, "newer, renamed")

    assert [c.id for c in store.list_for_owner(trip_id, "owner-1")] == [newer.id, older.id]
    assert [c.title for c in store.list_for_owner(trip_id, "editor-1")] == ["theirs"]


def test_delete_removes_the_conversation_and_its_messages(store: FirestoreConversationStore, trip_id: str) -> None:
    conversation = store.create(trip_id, "owner-1")
    store.append_turn(trip_id, conversation.id, [NewMessage(role="user", content="hi")])
    store.delete(trip_id, conversation.id)

    assert store.get(trip_id, conversation.id) is None
    assert store.list_messages(trip_id, conversation.id) == []
    with pytest.raises(ConversationNotFound):
        store.append_turn(trip_id, conversation.id, [NewMessage(role="user", content="again")])


def _stored(store: FirestoreConversationStore, trip_id: str, conversation_id: str) -> list[tuple[int, str, str]]:
    """The messages as their own documents hold them: what list_messages must always match."""
    messages = store._conversations(trip_id).document(conversation_id).collection("messages").order_by("seq")
    return [(d.get("seq"), d.get("role"), d.get("content") or "") for d in messages.stream()]


def _listed(messages: list) -> list[tuple[int, str, str]]:
    return [(m.seq, m.role, m.content or "") for m in messages]


def _turn(n: int, *, tools: bool = False, long: str = "") -> list[NewMessage]:
    middle = [NewMessage(role="assistant", tool_calls=[StoredToolCall(id=f"c{n}", name="get_day", arguments="{}")]),
              NewMessage(role="tool", content=f"result {n}{long}", tool_call_id=f"c{n}", name="get_day")] if tools else []
    return [NewMessage(role="user", content=f"question {n}"), *middle, NewMessage(role="assistant", content=f"answer {n}")]


def test_history_from_the_conversation_doc_matches_the_messages(store: FirestoreConversationStore, trip_id: str) -> None:
    """The last turns come from the conversation doc's copy (one read); every window and the full list match the
    messages themselves, whether or not get() read the doc first in the same request."""
    conversation = store.create(trip_id, "owner-1")
    for n in range(15):
        store.append_turn(trip_id, conversation.id, _turn(n, tools=n % 3 == 0))
    truth = _stored(store, trip_id, conversation.id)
    starts = store.get(trip_id, conversation.id).turn_starts  # type: ignore[union-attr]
    for from_seq in [0, *starts]:
        expected = [m for m in truth if m[0] >= from_seq]
        assert _listed(store.list_messages(trip_id, conversation.id, from_seq=from_seq)) == expected
        fresh = FirestoreConversationStore(store._db)  # a new request: list_messages reads the doc itself
        assert _listed(fresh.list_messages(trip_id, conversation.id, from_seq=from_seq)) == expected


def test_a_conversation_from_before_the_copy_reads_its_messages(store: FirestoreConversationStore, trip_id: str) -> None:
    conversation = store.create(trip_id, "owner-1")
    for n in range(3):
        store.append_turn(trip_id, conversation.id, _turn(n))
    ref = store._conversations(trip_id).document(conversation.id)
    ref.update({"recent": firestore.DELETE_FIELD})  # as stored before `recent` existed
    assert _listed(FirestoreConversationStore(store._db).list_messages(trip_id, conversation.id)) == _stored(
        store, trip_id, conversation.id)
    store.append_turn(trip_id, conversation.id, _turn(3))  # starts the copy from here
    assert _listed(FirestoreConversationStore(store._db).list_messages(trip_id, conversation.id)) == _stored(
        store, trip_id, conversation.id)


def test_a_turn_too_long_to_copy_is_read_from_the_messages(store: FirestoreConversationStore, trip_id: str) -> None:
    conversation = store.create(trip_id, "owner-1")
    store.append_turn(trip_id, conversation.id, _turn(0))
    noise = base64.b64encode(os.urandom(340_000)).decode()  # ~450 KB that won't compress under the copy's limit
    store.append_turn(trip_id, conversation.id, _turn(1, tools=True, long=noise))
    assert not store._conversations(trip_id).document(conversation.id).get().get("recent")
    store.append_turn(trip_id, conversation.id, _turn(2))
    assert _listed(FirestoreConversationStore(store._db).list_messages(trip_id, conversation.id)) == _stored(
        store, trip_id, conversation.id)
