"""Conversation routes: members only, each member sees only their own conversations."""

from trip_assistant.conversations.models import NewMessage, StoredToolCall
from trip_assistant.tests.helpers import EDITOR, OUTSIDER, OWNER, Harness


def test_create_list_get_rename_delete(harness: Harness) -> None:
    """A conversation can be created, listed, opened, renamed and deleted through the API."""
    created = harness.client.post(harness.url(), json={})
    assert created.status_code == 201
    conversation = created.json()
    assert conversation["title"] == ""
    assert conversation["messageCount"] == 0

    listed = harness.client.get(harness.url())
    assert [c["id"] for c in listed.json()] == [conversation["id"]]

    detail = harness.client.get(harness.url(f"/{conversation['id']}"))
    assert detail.status_code == 200
    assert detail.json()["messages"] == []

    renamed = harness.client.patch(harness.url(f"/{conversation['id']}"), json={"title": "  Day 2 dinner  "})
    assert renamed.status_code == 200
    assert renamed.json()["title"] == "Day 2 dinner"

    deleted = harness.client.delete(harness.url(f"/{conversation['id']}"))
    assert deleted.status_code == 204
    assert harness.client.get(harness.url()).json() == []
    assert harness.client.get(harness.url(f"/{conversation['id']}")).status_code == 404


def test_list_is_newest_first_and_only_mine(harness: Harness) -> None:
    first = harness.client.post(harness.url(), json={"title": "first"}).json()
    second = harness.client.post(harness.url(), json={"title": "second"}).json()
    harness.as_user(EDITOR)
    harness.client.post(harness.url(), json={"title": "editor's"})

    harness.as_user(OWNER)
    titles = [c["title"] for c in harness.client.get(harness.url()).json()]
    assert titles == ["second", "first"]
    assert {first["id"], second["id"]} == {c["id"] for c in harness.client.get(harness.url()).json()}


def test_another_members_conversation_is_not_found(harness: Harness) -> None:
    conversation = harness.client.post(harness.url(), json={}).json()
    harness.as_user(EDITOR)
    path = harness.url(f"/{conversation['id']}")

    for response in (
        harness.client.get(path),
        harness.client.patch(path, json={"title": "mine now"}),
        harness.client.delete(path),
        harness.client.post(f"{path}/messages", json={"content": "hi"}),
    ):
        assert response.status_code == 404
        assert response.json()["error"]["code"] == "CONVERSATION_NOT_FOUND"
    assert harness.store.get("trip-1", conversation["id"]) is not None


def test_non_member_is_forbidden(harness: Harness) -> None:
    harness.as_user(OUTSIDER)
    for response in (harness.client.get(harness.url()), harness.client.post(harness.url(), json={})):
        assert response.status_code == 403
        assert response.json()["error"]["code"] == "not_a_member"


def test_public_trip_visitor_is_still_forbidden(harness: Harness) -> None:
    harness.trips["trip-1"] = harness.trips["trip-1"].model_copy(update={"visibility": "public", "is_public": True})
    harness.as_user(OUTSIDER)
    assert harness.client.get(harness.url()).status_code == 403


def test_missing_trip_is_not_found(harness: Harness) -> None:
    response = harness.client.get(harness.url(trip_id="no-such-trip"))
    assert response.status_code == 404
    assert response.json()["error"]["code"] == "TRIP_NOT_FOUND"


def test_rename_needs_a_title(harness: Harness) -> None:
    conversation = harness.client.post(harness.url(), json={}).json()
    response = harness.client.patch(harness.url(f"/{conversation['id']}"), json={"title": "   "})
    assert response.status_code == 422


def test_malformed_conversation_id_is_rejected(harness: Harness) -> None:
    assert harness.client.get(harness.url("/..%2Fsecret")).status_code in (404, 422)
    assert harness.client.get(harness.url("/-bad")).status_code == 422


def test_detail_shows_questions_and_answers_but_not_tool_traffic(harness: Harness) -> None:
    conversation = harness.client.post(harness.url(), json={}).json()
    harness.store.append_turn(
        "trip-1",
        conversation["id"],
        [
            NewMessage(role="user", content="What's first on day 3?"),
            NewMessage(role="assistant", tool_calls=[StoredToolCall(id="c1", name="get_day", arguments='{"day":3}')]),
            NewMessage(role="tool", content='{"day":3}', tool_call_id="c1", name="get_day"),
            NewMessage(role="assistant", content="The Louvre at 09:00."),
        ],
    )
    messages = harness.client.get(harness.url(f"/{conversation['id']}")).json()["messages"]
    assert [(m["role"], m["content"]) for m in messages] == [
        ("user", "What's first on day 3?"),
        ("assistant", "The Louvre at 09:00."),
    ]
    assert [m["seq"] for m in messages] == [0, 3]
