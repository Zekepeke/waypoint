"""Files shared in the chat (Story 10): a question carries them to the model as a short block (replayed with it),
the chat shows them as chips, read_shared_file reads their text, and a booking in one goes on the itinerary at its
booked time, at a place the trip's data didn't have, and comes off again with Undo."""

from __future__ import annotations

from typing import Any

from trip_assistant.llm.fake import reply, tool_calls
from trip_assistant.prompts.builder import SHARED_FILES_HEADER
from trip_assistant.tests.helpers import EDITOR, TRIP_ID, Harness, parse_sse
from trip_assistant.tests.test_attachments import DINNER_ICS, make_pdf, upload

SEPTIME_ICS = DINNER_ICS.replace(b"Dinner at Le Comptoir", b"Dinner at Septime").replace(
    b"Le Comptoir du Relais, 9 Carrefour de l'Odeon, 75006 Paris", b"Septime, 80 Rue de Charonne, 75011 Paris")


def _share(harness: Harness, data: bytes = SEPTIME_ICS, name: str = "septime.ics") -> str:
    response = upload(harness, data, name, "text/calendar")
    assert response.status_code == 201, response.text
    return str(response.json()["id"])


def _ask(harness: Harness, conversation_id: str, content: str, ids: list[str]) -> list[tuple[str, dict[str, Any]]]:
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                   json={"content": content, "attachmentIds": ids})
    assert response.status_code == 200, response.text
    return parse_sse(response.text)


def _conversation(harness: Harness) -> str:
    return str(harness.client.post(harness.url(), json={}).json()["id"])


def test_a_shared_file_reaches_the_model_and_shows_as_a_chip(harness: Harness) -> None:
    file_id = _share(harness)
    harness.llm.scripts = [reply("That's dinner at Septime on day 2 at 19:30.")]
    conversation_id = _conversation(harness)
    events = _ask(harness, conversation_id, "", [file_id])

    question = harness.llm.calls[0].messages[-1].content or ""
    assert SHARED_FILES_HEADER in question
    assert f'[Shared file "septime.ics" (calendar file), file_id {file_id}]' in question
    assert "- event: Dinner at Septime | 2026-11-03 (Day 2) 19:30-21:15 | Septime, 80 Rue de Charonne" in question

    done = events[-1][1]["message"]
    detail = harness.client.get(harness.url(f"/{conversation_id}")).json()
    assert detail["conversation"]["title"] == "septime.ics"  # named after the file when nothing was typed
    assert detail["messages"][0]["attachments"] == [{"id": file_id, "filename": "septime.ics", "kind": "calendar"}]
    assert detail["messages"][0]["content"] == ""
    assert done["content"] == "That's dinner at Septime on day 2 at 19:30."


def test_later_turns_replay_a_shorter_block_the_same_every_time(harness: Harness) -> None:
    pdf = make_pdf(["Musee d'Orsay - Timed entry ticket", "Tuesday 3 November 2026, 14:00", "Entrance C"])
    harness.reader.answers = [{"text": "", "items": [{"kind": "ticket", "title": "Orsay entry", "date": "2026-11-03",
                                                      "start": "14:00", "place": "Musee d'Orsay"}]}]
    file_id = str(upload(harness, pdf, "orsay.pdf", "application/pdf").json()["id"])
    harness.llm.scripts = [reply("Orsay at 14:00 on day 2."), reply("At 14:00."), reply("Entrance C.")]
    conversation_id = _conversation(harness)
    _ask(harness, conversation_id, "What's this?", [file_id])
    first = harness.llm.calls[0].messages[-1].content or ""
    assert "What it says:" in first and "Entrance C" in first  # the text, with the question that shared it
    _ask(harness, conversation_id, "What time was that?", [])
    _ask(harness, conversation_id, "And which entrance?", [])
    replays = [[m.content or "" for m in call.messages if m.role == "user"][0] for call in harness.llm.calls[1:]]
    assert "- ticket: Orsay entry | 2026-11-03 (Day 2) 14:00" in replays[0]
    assert "What it says:" not in replays[0] and "Its text: read_shared_file." in replays[0]
    assert replays[0] == replays[1]  # stored, so each later prompt still begins with the one before
    assert "read_shared_file" in [t.name for t in harness.llm.calls[1].tools]  # the file is in the conversation


def test_a_message_needs_text_or_a_file(harness: Harness) -> None:
    conversation_id = _conversation(harness)
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"), json={"content": "  "})
    assert response.status_code == 422
    assert harness.llm.calls == []


def test_someone_elses_file_or_an_unknown_one_is_not_found(harness: Harness) -> None:
    file_id = _share(harness)
    harness.as_user(EDITOR)
    conversation_id = _conversation(harness)
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                   json={"content": "Add this", "attachmentIds": [file_id]})
    assert response.status_code == 404 and response.json()["error"]["code"] == "ATTACHMENT_NOT_FOUND"
    response = harness.client.post(harness.url(f"/{conversation_id}/messages"),
                                   json={"content": "Add this", "attachmentIds": ["0" * 32]})
    assert response.status_code == 404
    assert harness.llm.calls == []


def test_read_shared_file_pages_through_its_text(harness: Harness) -> None:
    file_id = _share(harness)
    harness.llm.scripts = [tool_calls(("read_shared_file", '{"file": "septime.ics"}')), reply("It says table for 2.")]
    _ask(harness, _conversation(harness), "How many people is the booking for?", [file_id])
    result = harness.llm.calls[1].messages[-1].content or ""
    assert '"found":true' in result and "Table for 2" in result


def test_read_shared_file_only_reads_files_from_this_conversation(harness: Harness) -> None:
    other = _share(harness)
    harness.llm.scripts = [tool_calls(("read_shared_file", f'{{"file": "{other}"}}')), reply("I can't see that file.")]
    _ask(harness, _conversation(harness), "What did my other file say?", [])
    assert '"found":false' in (harness.llm.calls[1].messages[-1].content or "")


def _book(harness: Harness, ops: str) -> dict[str, Any]:
    file_id = _share(harness)
    harness.llm.scripts = [tool_calls(("propose_plan_change", ops)), reply("I'd put your Septime booking on day 2.")]
    events = _ask(harness, _conversation(harness), "Add this to my trip", [file_id])
    change = next((data["change"] for name, data in events if name == "change_set"), None)
    assert change is not None, harness.llm.calls[-1].messages[-1].content
    return change


def _day2(harness: Harness) -> list[tuple[str, str, str]]:
    return [(a.name, a.start_time, a.end_time) for a in harness.changes.plan(TRIP_ID)[1].activities]


def test_a_booking_at_a_place_the_trip_doesnt_have_goes_in_at_its_time_and_undoes(harness: Harness) -> None:
    before = _day2(harness)
    change = _book(harness, '{"ops":[{"op":"remove","stop":"Dinner Place"},'
                            '{"op":"book","new_place":"Septime","day":2,"start":"19:30","end":"21:15"}]}')
    assert change["summary"] == ["Remove Dinner Place from day 2", "Book Septime on day 2, 19:30-21:15"]
    [day] = change["preview"]["days"]
    assert [(v["name"], v.get("change")) for v in day["after"]] == [("Eiffel Tower", None), ("Septime", "added")]
    assert "osm_septime" not in harness.changes.recs[TRIP_ID]  # nothing joins the trip until Apply

    assert harness.client.post(harness.change_url(change["id"], "apply")).status_code == 200
    assert _day2(harness) == [("Eiffel Tower", "10:00", "12:00"), ("Septime", "19:30", "21:15")]
    booked = harness.changes.recs[TRIP_ID]["osm_septime"]
    assert booked.status == "scheduled" and booked.category == "restaurant"

    assert harness.client.post(harness.change_url(change["id"], "undo")).status_code == 200
    assert _day2(harness) == before
    assert harness.changes.recs[TRIP_ID]["osm_septime"].status == "below_threshold"  # off the plan, not suggested


def test_booking_a_planned_place_moves_it_to_the_booked_time(harness: Harness) -> None:
    change = _book(harness, '{"ops":[{"op":"book","new_place":"Eiffel Tower","day":2,"start":"15:00"}]}')
    assert change["summary"] == ["Move Eiffel Tower on day 2 to 15:00-17:00"]


def test_a_booking_needs_its_day_and_time(harness: Harness) -> None:
    file_id = _share(harness)
    harness.llm.scripts = [tool_calls(("propose_plan_change", '{"ops":[{"op":"book","new_place":"Septime","day":2}]}')),
                           reply("Which time is it booked for?")]
    events = _ask(harness, _conversation(harness), "Add this", [file_id])
    assert "change_set" not in [name for name, _ in events]
    assert "fixed time" in (harness.llm.calls[1].messages[-1].content or "")


def test_a_booking_off_the_trip_is_refused_with_the_reason(harness: Harness) -> None:
    file_id = _share(harness)
    harness.llm.scripts = [
        tool_calls(("propose_plan_change", '{"ops":[{"op":"book","new_place":"Colosseum","day":2,"start":"10:00"}]}')),
        reply("The Colosseum is in Rome, not on this trip.")]
    _ask(harness, _conversation(harness), "Add this", [file_id])
    assert "In Rome, not on this trip" in (harness.llm.calls[1].messages[-1].content or "")


def test_a_booking_written_the_way_models_write_it_is_understood(harness: Harness) -> None:
    # As gpt-oss wrote it in an eval run (2026-11-02): a date for the day, "time", "duration" as text.
    booking = ('{"date":"2026-11-03","duration":"1h45m","op":"book","stop":"Septime","time":"19:30"}')
    file_id = _share(harness)
    # Story 12: 19:30 overlaps the planned 19:00-20:15 dinner, so the proposal check sends it back once; the model
    # takes the planned dinner out and books again.
    harness.llm.scripts = [tool_calls(("propose_plan_change", '{"ops":[' + booking + ']}')),
                           reply("I'd put your Septime booking on day 2."),
                           tool_calls(("propose_plan_change",
                                       '{"ops":[{"op":"remove","stop":"Dinner Place"},' + booking + ']}')),
                           reply("I'd put your Septime booking on day 2 in place of the planned dinner.")]
    events = _ask(harness, _conversation(harness), "Add this to my trip", [file_id])
    assert "overlaps the planned meal Dinner Place (19:00-20:15); remove or move the planned meal" in (harness.llm.calls[2].messages[-1].content or "")
    change = next(data["change"] for name, data in events if name == "change_set")
    assert "Book Septime on day 2, 19:30-21:15" in change["summary"]


def test_a_booking_on_a_date_off_the_trip_says_which_dates_it_has(harness: Harness) -> None:
    file_id = _share(harness)
    harness.llm.scripts = [
        tool_calls(("propose_plan_change", '{"ops":[{"op":"book","stop":"Septime","date":"2026-11-10","time":"7pm"}]}')),
        reply("That's after the trip.")]
    _ask(harness, _conversation(harness), "Add this", [file_id])
    assert "2026-11-10 isn't a day of this trip; it runs 2026-11-02 to 2026-11-04" in (
        harness.llm.calls[1].messages[-1].content or "")


def test_a_retime_written_with_new_start_and_new_end_is_understood(harness: Harness) -> None:
    # As gpt-oss wrote it in an eval run (2026-11-02), which cost a model call to fix before.
    from trip_assistant.tools.write.plan import PlanOp

    op = PlanOp.model_validate({"new_end": "21:45", "new_start": "20:30", "op": "retime", "stop": "Dinner Place"})
    assert (op.start, op.end) == ("20:30", "21:45")


def test_read_shared_file_finds_the_passage_that_answers_deep_in_a_long_file() -> None:
    from trip_assistant.tools.read.attachments import matching_passages

    text = ("Booking confirmation. " + "General conditions of sale apply. " * 300
            + "House rules: check-out by 12:00. Luggage can be left at the concierge desk until 18:00. Breakfast at 7.")
    [passage] = matching_passages(text, "can we leave bags after checking out")
    assert "concierge desk until 18:00" in passage
    assert matching_passages(text, "swimming pool") == []


def test_a_booking_that_names_the_planned_stop_it_replaces_books_the_venue_instead(harness: Harness) -> None:
    # As gpt-oss wrote it in an eval run (2026-11-02): the venue, and the planned dinner it takes the place of.
    change = _book(harness, '{"ops":[{"date":"2026-11-03","op":"book","stop":"Dinner Place",'
                            '"time":"19:30-21:15","venue":"Septime"}]}')
    assert change["summary"] == ["Book Septime on day 2, 19:30-21:15 instead of Dinner Place"]
    [day] = change["preview"]["days"]
    assert [v["name"] for v in day["after"]] == ["Eiffel Tower", "Septime"]


def test_a_booking_whose_start_carries_its_date_needs_no_day(harness: Harness) -> None:
    change = _book(harness, '{"ops":[{"op":"book","new_place":"Septime","start":"2026-11-03T20:30",'
                            '"end":"2026-11-03T22:00"}]}')
    assert change["summary"] == ["Book Septime on day 2, 20:30-22:00"]


ROSCIOLI_ICS = DINNER_ICS.replace(b"Dinner at Le Comptoir", b"Dinner reservation - Roscioli").replace(
    b"Le Comptoir du Relais, 9 Carrefour de l'Odeon, 75006 Paris", b"Salumeria Roscioli, Via dei Giubbonari 21, Paris")


def test_a_booking_goes_to_the_place_at_its_address_when_several_share_the_name(harness: Harness) -> None:
    # Seen live (2026-11-04): a reservation titled "Roscioli" went to the Roscioli bakery across town, whose hours then
    # made a false "closed" warning. The file's address picks the restaurant.
    file_id = _share(harness, ROSCIOLI_ICS, "roscioli.ics")
    booking = '{"op":"book","new_place":"Roscioli","day":2,"start":"19:30","end":"21:00"}'
    # Story 12: it overlaps the planned dinner; the proposal check sends it back once and the model fixes it.
    harness.llm.scripts = [tool_calls(("propose_plan_change", '{"ops":[' + booking + ']}')),
                           reply("I'd put your Roscioli dinner on day 2."),
                           tool_calls(("propose_plan_change",
                                       '{"ops":[{"op":"remove","stop":"Dinner Place"},' + booking + ']}')),
                           reply("I'd put your Roscioli dinner on day 2 in place of the planned dinner.")]
    events = _ask(harness, _conversation(harness), "", [file_id])
    assert "overlaps the planned meal Dinner Place (19:00-20:15); remove or move the planned meal" in (harness.llm.calls[2].messages[-1].content or "")
    change = next(data["change"] for name, data in events if name == "change_set")
    added = [v for v in change["preview"]["days"][0]["after"] if v.get("change") == "added"]
    assert [(v["placeId"], v["start"]) for v in added] == [("osm_roscioli", "19:30")]
    assert not any(c["kind"] == "closed" for c in change.get("conflicts", []))


def test_the_address_given_with_a_booking_picks_the_place_too(harness: Harness) -> None:
    booking = ('{"op":"book","new_place":"Roscioli","day":2,"start":"19:30","end":"21:00",'
               '"address":"Via dei Giubbonari 21"}')
    # Story 12: it overlaps the planned dinner; the proposal check sends it back once and the model fixes it.
    harness.llm.scripts = [tool_calls(("propose_plan_change", '{"ops":[' + booking + ']}')),
                           reply("Booked in."),
                           tool_calls(("propose_plan_change",
                                       '{"ops":[{"op":"remove","stop":"Dinner Place"},' + booking + ']}')),
                           reply("Booked in, in place of the planned dinner.")]
    events = _ask(harness, _conversation(harness), "I have a table at Roscioli on Via dei Giubbonari at 7:30 on day 2", [])
    change = next(data["change"] for name, data in events if name == "change_set")
    assert "Book Roscioli Salumeria con Cucina on day 2, 19:30-21:00" in change["summary"]
    # Without an address there's no telling them apart beyond the name: the exact name wins, as before.
    harness.llm.scripts = [tool_calls(("propose_plan_change", '{"ops":[{"op":"book","new_place":"Roscioli","day":2,'
                                                             '"start":"08:00","end":"08:30"}]}')),
                           reply("Booked in.")]
    events = _ask(harness, _conversation(harness), "Breakfast at Roscioli at 8 on day 2", [])
    change = next(data["change"] for name, data in events if name == "change_set")
    assert "Book Roscioli on day 2, 08:00-08:30" in change["summary"]
