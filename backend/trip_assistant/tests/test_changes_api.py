"""Proposed changes end to end: a turn proposes one (and the trip is untouched), the chat gets it as a change_set
event and with the saved answer, and Apply writes it in one transaction (keeping what it replaced) unless the trip
moved on; Discard writes nothing. Owners and editors get the edit tools; viewers don't."""

from typing import Any

from app.main import app
from trip_assistant.api.dependencies import get_tool_registry
from trip_assistant.llm.fake import reply, tool_calls
from trip_assistant.tests import trip_fixtures as fx
from trip_assistant.tests.helpers import EDITOR, OUTSIDER, TRIP_ID, VIEWER, Harness, event_names, parse_sse

RELAX_DAY_1 = [
    tool_calls(("relax_day", '{"day": 1, "drop": ["Musée d\'Orsay"]}')),
    reply("I've drafted a lighter day 1 without Musée d'Orsay. Tap Apply to make it so."),
]


def _propose(harness: Harness, scripts: list[Any] = RELAX_DAY_1,
             question: str = "Relax day 1") -> tuple[str, list[tuple[str, dict[str, object]]]]:
    harness.llm.scripts = list(scripts)
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    # The question names the days the scripted edit changes: the proposal check (Story 12) holds a change to them.
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": question})
    assert response.status_code == 200
    return conversation_id, parse_sse(response.text)


def _change(events: list[tuple[str, dict[str, object]]]) -> dict[str, Any]:
    data = next(data for name, data in events if name == "change_set")
    change = data["change"]
    assert isinstance(change, dict)
    return change


def _day1(harness: Harness) -> list[str]:
    return [a.name for a in harness.changes.plan(TRIP_ID)[0].activities]


def test_a_proposal_streams_with_the_answer_and_changes_nothing(harness: Harness) -> None:
    conversation_id, events = _propose(harness)
    assert event_names(events)[-2:] == ["change_set", "done"]
    change = _change(events)
    assert change["status"] == "pending"
    assert change["summary"] == ["Make day 1 more relaxed: drop Musée d'Orsay"]
    [day] = change["preview"]["days"]
    assert day["dayNumber"] == 1
    assert [(v["name"], v.get("change")) for v in day["before"]] == [
        ("Louvre Museum", None), ("Bistro Lunch", None), ("Musée d'Orsay", "removed")]
    assert [v["name"] for v in day["after"]] == ["Louvre Museum", "Bistro Lunch"]
    done = events[-1][1]["message"]
    assert isinstance(done, dict) and done["change"]["id"] == change["id"]

    assert _day1(harness) == ["Louvre Museum", "Bistro Lunch", "Musée d'Orsay"]  # nothing applied yet
    detail = harness.client.get(harness.url(f"/{conversation_id}")).json()
    assert detail["messages"][-1]["change"]["status"] == "pending"


def test_apply_writes_the_change_and_keeps_what_it_replaced(harness: Harness) -> None:
    conversation_id, events = _propose(harness)
    change_id = _change(events)["id"]

    applied = harness.client.post(harness.change_url(change_id, "apply"))
    assert applied.status_code == 200, applied.text
    assert applied.json()["status"] == "applied" and applied.json()["appliedAt"]
    assert _day1(harness) == ["Louvre Museum", "Bistro Lunch"]
    # Days 2 and 3 weren't written; day 1 as it was is kept for Undo.
    assert [d.date for d in harness.changes.before[(TRIP_ID, change_id)].values()] == [fx.MONDAY]
    stored = harness.changes.get(TRIP_ID, change_id)
    assert stored is not None and stored.after_version and stored.after_version != stored.base_version

    again = harness.client.post(harness.change_url(change_id, "apply"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "CHANGE_ALREADY_DECIDED"
    detail = harness.client.get(harness.url(f"/{conversation_id}")).json()
    assert detail["messages"][-1]["change"]["status"] == "applied"


def test_a_change_into_a_closed_slot_carries_its_warning_and_still_applies(harness: Harness) -> None:
    # The Louvre is closed on Tuesdays (day 2): the traveler asked for it, so it's proposed, warned about and applied.
    _, events = _propose(harness, [
        tool_calls(("propose_plan_change", '{"ops":[{"op":"move","stop":"Louvre","day":2}]}')),
        reply("I'd move the Louvre to day 2. Heads up: it's closed on Tuesdays."),
    ], question="Move the Louvre to day 2")
    change = _change(events)
    assert any("closed on Tuesdays" in w for w in change["warnings"])

    applied = harness.client.post(harness.change_url(change["id"], "apply"))
    assert applied.status_code == 200, applied.text
    day2 = harness.changes.plan(TRIP_ID)[1].activities
    assert "Louvre Museum" in [a.name for a in day2]


def test_a_stale_proposal_is_refused(harness: Harness) -> None:
    _, events = _propose(harness)
    change_id = _change(events)["id"]
    # Someone edits day 3 by hand after the proposal.
    days = harness.changes.days[TRIP_ID]
    day3 = days[fx.days()[2].date]
    days[day3.date] = day3.model_copy(update={"activities": []})

    stale = harness.client.post(harness.change_url(change_id, "apply"))
    assert stale.status_code == 409 and stale.json()["error"]["code"] == "CHANGE_STALE"
    assert _day1(harness) == ["Louvre Museum", "Bistro Lunch", "Musée d'Orsay"]
    stored = harness.changes.get(TRIP_ID, change_id)
    assert stored is not None and stored.status == "pending"


def test_discard_changes_nothing(harness: Harness) -> None:
    _, events = _propose(harness)
    change_id = _change(events)["id"]
    discarded = harness.client.post(harness.change_url(change_id, "discard"))
    assert discarded.status_code == 200 and discarded.json()["status"] == "discarded"
    assert _day1(harness) == ["Louvre Museum", "Bistro Lunch", "Musée d'Orsay"]
    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 409


def test_a_change_is_private_and_needs_edit_rights(harness: Harness) -> None:
    _, events = _propose(harness)
    change_id = _change(events)["id"]
    harness.as_user(EDITOR)  # another editor: someone else's change is reported missing
    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 404
    harness.as_user(OUTSIDER)
    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 403
    harness.trips[TRIP_ID] = fx.trip().model_copy(update={"trip_members": {
        **fx.trip().trip_members, VIEWER: fx.trip().trip_members[EDITOR].model_copy(update={"role": "viewer"})}})
    harness.as_user(VIEWER)
    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 403


def test_viewers_get_only_the_read_only_tools(harness: Harness) -> None:
    trip = fx.trip()
    harness.trips[TRIP_ID] = trip.model_copy(update={"trip_members": {
        **trip.trip_members, VIEWER: trip.trip_members[EDITOR].model_copy(update={"role": "viewer"})}})
    app.dependency_overrides.pop(get_tool_registry, None)
    harness.as_user(VIEWER)
    harness.llm.scripts = [reply("Only the trip's owner and editors can change it.")]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    events = parse_sse(harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                           json={"content": "Relax day 1"}).text)
    assert "change_set" not in event_names(events)
    offered = {tool.name for tool in harness.llm.calls[-1].tools}
    assert "get_day" in offered and "relax_day" not in offered and "propose_plan_change" not in offered

    harness.as_user(EDITOR)
    harness.llm.scripts = [reply("Sure.")]
    conversation_id = str(harness.client.post(harness.url(), json={}).json()["id"])
    harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "Hi"})
    assert "propose_plan_change" in {tool.name for tool in harness.llm.calls[-1].tools}


def test_undo_puts_the_trip_back_exactly(harness: Harness) -> None:
    _, events = _propose(harness, [
        tool_calls(("propose_plan_change", '{"ops": [{"op": "replace", "stop": "Musée Rodin", '
                                           '"new_place": "Sainte-Chapelle"}]}')),
        reply("Drafted: Sainte-Chapelle instead of Musée Rodin on day 3."),
    ], question="Swap Musée Rodin for Sainte-Chapelle on day 3")
    change_id = _change(events)["id"]
    before_days = [d.model_dump() for d in harness.changes.plan(TRIP_ID)]
    before_statuses = {pid: (r.status, r.scheduled_date) for pid, r in harness.changes.recs[TRIP_ID].items()}

    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 200
    assert harness.changes.recs[TRIP_ID]["p_sainte"].status == "scheduled"

    undone = harness.client.post(harness.change_url(change_id, "undo"))
    assert undone.status_code == 200, undone.text
    assert undone.json()["status"] == "undone" and undone.json()["undoneAt"]
    assert [d.model_dump() for d in harness.changes.plan(TRIP_ID)] == before_days
    assert {pid: (r.status, r.scheduled_date) for pid, r in harness.changes.recs[TRIP_ID].items()} == before_statuses
    again = harness.client.post(harness.change_url(change_id, "undo"))
    assert again.status_code == 409 and again.json()["error"]["code"] == "CHANGE_ALREADY_DECIDED"


def test_undo_refuses_once_the_trip_changed_again(harness: Harness) -> None:
    _, events = _propose(harness)
    change_id = _change(events)["id"]
    assert harness.client.post(harness.change_url(change_id, "apply")).status_code == 200
    days = harness.changes.days[TRIP_ID]
    day2 = days[fx.days()[1].date]
    days[day2.date] = day2.model_copy(update={"activities": day2.activities[:1]})  # a hand edit after applying

    refused = harness.client.post(harness.change_url(change_id, "undo"))
    assert refused.status_code == 409 and refused.json()["error"]["code"] == "CHANGE_STALE"
    assert "undo those first" in refused.json()["error"]["message"].lower()
    assert _day1(harness) == ["Louvre Museum", "Bistro Lunch"]  # nothing was put back


def test_only_an_applied_change_can_be_undone(harness: Harness) -> None:
    _, events = _propose(harness)
    change_id = _change(events)["id"]
    assert harness.client.post(harness.change_url(change_id, "undo")).status_code == 409
