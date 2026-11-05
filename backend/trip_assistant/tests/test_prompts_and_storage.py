"""Prompt assembly, conversation titles, and the in-memory store's ordering rules."""

from datetime import datetime, timezone

import pytest

from app.errors import ConversationNotFound
from trip_assistant.api.schemas import title_from_message
from trip_assistant.conversations.models import NewMessage, StoredMessage, StoredToolCall
from trip_assistant.conversations.repository import InMemoryConversationStore
from trip_assistant.prompts.builder import (
    build_messages,
    format_local_time,
    history_messages,
    history_window_start,
    user_message,
)


def _stored(seq: int, role: str, **fields: object) -> StoredMessage:
    return StoredMessage.model_validate(
        {"id": f"m{seq}", "seq": seq, "role": role, "createdAt": datetime.now(timezone.utc), **fields}
    )


def test_history_replays_questions_and_answers_only() -> None:
    stored = [
        _stored(0, "user", content="What's first on day 3?", localTime="Friday 2026-11-06 20:00"),
        _stored(1, "assistant", toolCalls=[StoredToolCall(id="c1", name="get_day", arguments='{"day":3}')]),
        _stored(2, "tool", content='{"day":3,"first":"Louvre"}', toolCallId="c1", name="get_day"),
        _stored(3, "assistant", content="The Louvre at 09:00."),
        _stored(4, "user", content="And day 4?"),
        _stored(5, "assistant", content="Orsay at 10:00."),
    ]
    assert [(m.role, m.content) for m in history_messages(stored)] == [
        ("user", "(Sent Friday 2026-11-06 20:00 traveler's local time)\nWhat's first on day 3?"),
        ("assistant", "The Louvre at 09:00."),
        ("user", "And day 4?"),
        ("assistant", "Orsay at 10:00."),
    ]


@pytest.mark.parametrize(
    ("turns", "start"),
    [(0, 0), (3, 0), (7, 0), (8, 4), (11, 4), (12, 8), (15, 8), (16, 12)],
)
def test_history_window_start_moves_in_jumps(turns: int, start: int) -> None:
    """The window of past turns replayed to the model moves in steps, so the prompt stays the same between steps."""
    assert history_window_start(turns) == start


def test_question_carries_the_travelers_local_time() -> None:
    local_time = format_local_time(datetime(2026, 11, 7, 18, 30))
    assert local_time == "Saturday 2026-11-07 18:30"
    assert user_message("What's next?", local_time).content == "(Sent Saturday 2026-11-07 18:30 traveler's local time)\nWhat's next?"
    assert user_message("hi", None).content == "hi"


def test_summary_goes_after_the_trip_section() -> None:
    """A summary of earlier turns goes after the rules and the trip data in the system prompt."""
    messages = build_messages(rules="RULES", trip_section="TRIP", summary="They asked about day 2.", history=[], question="q")
    assert messages[0].content == "RULES\n\n# Trip\nTRIP\n\n# Earlier in this conversation\nThey asked about day 2."
    assert [m.role for m in messages] == ["system", "user"]


@pytest.mark.parametrize(
    ("text", "title"),
    [
        ("  When is\nmy trip? ", "When is my trip?"),
        ("x" * 70, "x" * 60 + "…"),
    ],
)
def test_titles_come_from_the_first_question(text: str, title: str) -> None:
    assert title_from_message(text) == title


def test_store_numbers_messages_densely_and_records_turn_starts() -> None:
    store = InMemoryConversationStore()
    conversation = store.create("trip-1", "owner-1")
    store.append_turn("trip-1", conversation.id, [NewMessage(role="user", content="a"), NewMessage(role="assistant", content="b")], title_if_empty="a")
    store.append_turn(
        "trip-1",
        conversation.id,
        [
            NewMessage(role="user", content="c"),
            NewMessage(role="assistant", tool_calls=[StoredToolCall(id="c1", name="get_day", arguments="{}")]),
            NewMessage(role="tool", content="{}", tool_call_id="c1"),
            NewMessage(role="assistant", content="d"),
        ],
        title_if_empty="c",
    )

    assert [m.seq for m in store.list_messages("trip-1", conversation.id)] == [0, 1, 2, 3, 4, 5]
    assert [m.content for m in store.list_messages("trip-1", conversation.id, from_seq=2)][0] == "c"
    saved = store.get("trip-1", conversation.id)
    assert saved is not None
    assert (saved.title, saved.message_count, saved.turn_starts) == ("a", 6, [0, 2])


def test_a_turn_must_start_with_the_question() -> None:
    store = InMemoryConversationStore()
    conversation = store.create("trip-1", "owner-1")
    with pytest.raises(ValueError):
        store.append_turn("trip-1", conversation.id, [NewMessage(role="assistant", content="b")])


def test_store_rejects_appending_to_a_deleted_conversation() -> None:
    store = InMemoryConversationStore()
    conversation = store.create("trip-1", "owner-1")
    store.delete("trip-1", conversation.id)
    with pytest.raises(ConversationNotFound):
        store.append_turn("trip-1", conversation.id, [NewMessage(role="user", content="a")])
