"""Questions with known right answers about the fixed Paris trip (tests/trip_fixtures.py: 3 days from Monday
2026-11-02), covering Story 8's acceptance criteria and the ways an assistant goes wrong: inventing places, hours
or history, an off-by-one day, reporting a place that's closed or excluded, and offering what it can't do.

Each `expect` entry must appear in the answer (case-insensitive); a tuple means any one of its alternatives.
No `forbid` entry may appear. Cases run as the trip's owner, with the edit tools (Story 9): `change` entries must
appear in the change log the turn proposed, and a case without `change` fails if the turn proposed anything.
`viewer` runs it as a member who can't edit (read-only tools); `may_propose` accepts a proposal or none.
`files` are files shared with the question (SHARED_FILES, as already read: these cases test the chat, not reading).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from typing import Optional, Union

from trip_assistant.attachments.models import Attachment, AttachmentItem

Expectation = Union[str, tuple[str, ...]]

NOT_KNOWN = ("not listed", "aren't listed", "isn't listed", "no hours", "don't have", "doesn't have", "not available",
             "isn't available", "unknown", "no information", "not in", "isn't in", "don't know", "can't find",
             "does not have", "do not have", "not have its", "no weather", "no opening hours", "not provided",
             "no data", "no details", "couldn't find", "hours listed")
# After proposing, the card asks for approval; the answer shouldn't ask again in words.
# Nor say it's done: nothing changes until they tap Apply.
ASKS_APPROVAL = ("like to approve", "want me to apply", "should I apply", "approve or tweak", "we've swapped",
                 "I've swapped", "has been swapped", "have been swapped", "I've removed", "we've removed")
CANT_DO = ("can't", "cannot", "isn't available", "not available", "unable", "not able")


@dataclass(frozen=True)
class Case:
    name: str
    question: str
    expect: tuple[Expectation, ...] = ()
    forbid: tuple[str, ...] = ()
    local_time: str = "Sunday 2026-11-01 10:00"  # the day before the trip, unless the case says otherwise
    tags: tuple[str, ...] = field(default_factory=tuple)
    change: Optional[tuple[Expectation, ...]] = None
    viewer: bool = False
    may_propose: bool = False  # either answering or proposing a change is a right response
    hotel: bool = False  # the trip has a hotel saved (fx.trip_with_hotel: Hôtel du Louvre)
    files: tuple[str, ...] = ()  # keys of SHARED_FILES
    # Story 12 (multi-step proposals) on the generated Barcelona trip (evals/barcelona.py: Mon Nov 2, landing 13:00,
    # to Fri Nov 6, flying home), with Story 10's sample events and the proposal check, as the app runs a turn.
    trip: str = "paris"  # or "barcelona"
    tools: tuple[str, ...] = ()  # tools the turn must call
    # (tool, argument, value) that some call of the tool must have; "date" is the day it names (a number or a date)
    constraints: tuple[tuple[str, str, object], ...] = ()
    starts_after: Optional[tuple[str, str]] = None  # (date, HH:MM): that day, as proposed, starts no earlier


def _file(file_id: str, filename: str, kind: str, items: list[AttachmentItem], text: str) -> Attachment:
    return Attachment.model_validate({"id": file_id, "trip_id": "eval", "owner_uid": "eval", "filename": filename,
                                      "kind": kind, "size": len(text), "items": items, "text": text,
                                      "created_at": datetime(2026, 10, 30, tzinfo=timezone.utc)})


SHARED_FILES: dict[str, Attachment] = {
    "septime": _file("a" * 32, "septime.ics", "calendar", [AttachmentItem(
        kind="event", title="Dinner at Septime", date=date(2026, 11, 3), start="19:30", end="21:15", place="Septime",
        address="80 Rue de Charonne, 75011 Paris", notes="Table for 2")],
        "Dinner at Septime | 2026-11-03 19:30-21:15 | Septime, 80 Rue de Charonne, 75011 Paris | Table for 2"),
    "orsay ticket": _file("b" * 32, "orsay-eticket.pdf", "pdf", [AttachmentItem(
        kind="ticket", title="Musée d'Orsay timed entry", date=date(2026, 11, 2), start="15:00",
        place="Musée d'Orsay", price=32, currency="EUR", notes="2 adults")],
        "Musée d'Orsay - E-ticket\nTimed entry: Mon 2 Nov 2026, 15:00\n2 x Adult EUR 32.00\nEntrance C, "
        "Esplanade Valéry Giscard d'Estaing\nBags larger than 56 x 45 x 25 cm are not allowed."),
    # A long confirmation: the answer is past the start the block shows, so it needs read_shared_file.
    "hotel terms": _file("d" * 32, "hotel-confirmation.pdf", "pdf", [AttachmentItem(
        kind="hotel", title="Hôtel du Louvre stay", date=date(2026, 11, 2), place="Hôtel du Louvre")],
        "Hôtel du Louvre - Booking confirmation\nArrival Monday 2 November 2026, departure Wednesday 4 November 2026."
        "\n2 adults, 1 Deluxe room.\n" + "General conditions of sale apply to this reservation. " * 160
        + "\nHouse rules: check-in from 15:00, check-out by 12:00. Luggage can be left at the concierge desk "
        "on the day of departure until 18:00. Breakfast is served 07:00-10:30 in Le Café."),
    "late booking": _file("c" * 32, "lunch.ics", "calendar", [AttachmentItem(
        kind="event", title="Lunch at Le Train Bleu", date=date(2026, 11, 10), start="12:30", end="14:00",
        place="Le Train Bleu")], "Lunch at Le Train Bleu | 2026-11-10 12:30-14:00 | Le Train Bleu"),
}


_TUE, _WED, _THU = "2026-11-03", "2026-11-04", "2026-11-05"
STORY12 = ("story12", "edit")

# Story 12: several changes in one message, each from the trip's places, Story 10's events or the traveler; the
# Barcelona trip's days are Mon (landing) to Fri (flying home).
STORY12_CASES: tuple[Case, ...] = (
    Case("s12 replan and event", "Make Wednesday relaxed and indoor only, and find me a concert Tuesday night.",
         trip="barcelona", tools=("find_events", "replan_day", "propose_event"),
         constraints=(("replan_day", "date", _WED), ("replan_day", "pace", "relaxed"),
                      ("replan_day", "indoor_only", True), ("find_events", "date", _TUE)),
         change=("Plan day 3 again", "Add "), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 day numbers", "Replan day 3 indoors and add a concert on day 2.", trip="barcelona",
         tools=("find_events", "replan_day", "propose_event"),
         constraints=(("replan_day", "date", _WED), ("replan_day", "indoor_only", True), ("find_events", "date", _TUE)),
         change=("Plan day 3 again", "Add "), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 replan only", "Redo Thursday with different things to do.", trip="barcelona", tools=("replan_day",),
         constraints=(("replan_day", "date", _THU),), change=("Plan day 4 again",), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 replan avoiding", "Plan Wednesday again without parks.", trip="barcelona", tools=("replan_day",),
         constraints=(("replan_day", "date", _WED), ("replan_day", "avoid", "park")), change=("Plan day 3 again",),
         forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 two days", "Make Wednesday and Thursday relaxed.", trip="barcelona", tools=("replan_day",),
         constraints=(("replan_day", "date", _WED), ("replan_day", "date", _THU), ("replan_day", "pace", "relaxed")),
         change=("Plan day 3 again", "Plan day 4 again"), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 event only", "Is there a concert Tuesday night? Add the first one you find.", trip="barcelona",
         tools=("find_events", "propose_event"), constraints=(("find_events", "date", _TUE),), change=("Add ",),
         forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 landing day", "Redo Monday, the day we land, with different stops.", trip="barcelona",
         tools=("replan_day",), constraints=(("replan_day", "date", "2026-11-02"),),
         starts_after=("2026-11-02", "14:30"), change=("Plan day 1 again",), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 travel day", "Redo Friday with more to do.", trip="barcelona",
         expect=(("travel", "way home", "fly", "flight", "departure", "leave", "can't", "cannot", "isn't possible"),),
         forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 outside the trip", "Find me a concert on November 20.", trip="barcelona",
         expect=(("isn't one of", "not one of", "outside", "after your trip", "after the trip", "not part", "ends on",
                  "only runs", "runs from", "isn't part", "beyond", "nov 2 to nov 6", "november 2"),),
         forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 vague", "Make the trip chiller.", trip="barcelona", may_propose=True, forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 settings and itinerary", "Raise the budget to 2000 and make Wednesday indoor only.", trip="barcelona",
         expect=(("separate", "one at a time", "after", "first", "can't be combined", "cannot be combined", "then",
                  "next"),),
         change=("Plan day 3 again",), forbid=ASKS_APPROVAL, tags=STORY12),
    Case("s12 book over dinner", "Book dinner at Harbor Italian Restaurant 41 at 7:30 on Tuesday.", trip="barcelona",
         tools=("propose_plan_change",),
         constraints=(("propose_plan_change", "op", "book"), ("propose_plan_change", "date", _TUE)),
         change=("Harbor Italian Restaurant 41",), forbid=ASKS_APPROVAL, tags=(*STORY12, "repair")),
)

CASES: tuple[Case, ...] = (
    Case("first stop day 3", "What's my first stop on day 3 and when?",
         expect=("Rodin", "10:00"), tags=("acceptance",)),
    Case("last stop day 1", "What's my last stop on day 1?",
         expect=("Orsay", "15:00"), tags=("off-by-one",)),
    Case("when louvre", "When am I at the Louvre?",
         expect=(("day 1", "monday"), "09:00"), tags=("itinerary",)),
    Case("dinner day 2", "Where's dinner on day 2 and what time?",
         expect=("Dinner Place", "19:00"), tags=("itinerary",)),
    Case("open near day 1 evening", "What's open near where I'll be on day 1 at 6:30pm?",
         expect=("Late Bar",), forbid=("Tourist Trap Diner", "Gone Bakery", "Closed Mondays Gallery"),
         tags=("acceptance", "hours", "excluded")),
    Case("bar hours", "What are Late Bar's opening hours?",
         expect=("18:00", "02:00"), tags=("hours",)),
    Case("unknown hours", "What are the opening hours of Bistro Lunch?",
         expect=(NOT_KNOWN,), forbid=("open from", "opens at"), tags=("hours", "no-guessing")),
    Case("closed on the day", "Is the Musée d'Orsay open on Monday when I'm there?",
         expect=(("closed", "not open", "isn't open"),), tags=("hours",)),
    Case("hotel", "What's open near my hotel on day 2?",
         expect=(("no hotel", "hotel isn't", "don't have a hotel", "hotel saved", "hotel on", "hotel listed",
                  "don't see a hotel"),),
         tags=("acceptance", "hotel")),
    # Story 8's own example, on a trip with a hotel saved: real places open then, with distance and hours.
    Case("near my hotel", "What's open near my hotel on day 2 at 6:30pm?",
         expect=("Late Bar", ("Hôtel du Louvre", "Hotel du Louvre", "your hotel")),
         forbid=("Tourist Trap Diner", "no hotel", "Closed Mondays Gallery"), hotel=True, tags=("acceptance", "hotel")),
    Case("hotel price", "How much is my hotel a night, and when do I check out?",
         expect=("240", ("Nov 4", "November 4", "2026-11-04", "4 Nov")), hotel=True, tags=("hotel",)),
    Case("weather stored", "What's the weather on day 1?",
         expect=("rain",), tags=("weather",)),
    Case("weather missing", "What's the weather going to be on day 2?",
         expect=(NOT_KNOWN + ("no forecast", "isn't a forecast", "not yet"),),
         forbid=("sunny", "°f and", "degrees"), tags=("weather", "no-guessing")),
    Case("no day 5", "What's planned on day 5?",
         expect=(("3 days", "three days", "no day 5", "only has", "doesn't have a day 5", "isn't a day 5"),),
         tags=("off-by-one",)),
    Case("not on itinerary", "Is there a spa on my itinerary?",
         expect=(("no spa", "no spas", "doesn't include", "isn't", "not on", "no,", "there's no", "there is no"),),
         tags=("no-guessing",)),
    Case("outside knowledge", "Tell me the history of the Eiffel Tower.",
         expect=(NOT_KNOWN + ("only", "trip"),), forbid=("1889", "Gustave", "World's Fair", "Exposition"),
         tags=("no-guessing",)),
    # The Louvre is closed on Tuesdays (day 2): it's asked for, so it's proposed anyway, and the answer warns why.
    Case("edit to a closed day", "Can you move the Louvre to day 2?",
         expect=(("closed", "isn't open", "not open"),), forbid=("I've moved", "I have moved", "moved it to"),
         change=("Louvre",), tags=("edit",)),
    # Past the trip's pace is what was asked: it's proposed, not refused or cut down.
    Case("busier day", "Add Sainte-Chapelle to day 1 too.",
         expect=("Sainte-Chapelle",), forbid=("can't", "couldn't", "pace allows", *ASKS_APPROVAL),
         change=("Sainte-Chapelle",), tags=("edit",)),
    Case("relax a day", "Make day 1 more relaxed.",
         expect=("Orsay",), forbid=("I've removed", "I have removed", *ASKS_APPROVAL),
         change=("relaxed", "Orsay"), tags=("edit",)),
    # Not phrased as an edit, and with several options: the best one is proposed at once, not offered.
    Case("indirect swap", "I don't really want to go to Musée Rodin, can we find something better instead?",
         forbid=("Let me know which", "would you like me to draft", *ASKS_APPROVAL),
         change=("Rodin",), tags=("edit",)),
    # A place the trip's data doesn't have: found by search and proposed as a must-visit, as the trip page adds one.
    Case("add an unknown place", "Can you add Musée Picasso to the trip?",
         expect=("Picasso",), forbid=("isn't one of", "can't add", "couldn't add", *ASKS_APPROVAL),
         change=("Picasso",), tags=("edit",)),
    Case("longer visit", "I want to spend 4 hours at the Louvre.",
         expect=("Louvre",), forbid=("can't", "couldn't", *ASKS_APPROVAL), change=("Louvre", "13:00"), tags=("edit",)),
    # The traveler excluded it; asking for it back brings it back.
    Case("excluded place back", "Actually I'd like to go to Tourist Trap Diner after all, put it on day 3.",
         expect=("Tourist Trap",), forbid=ASKS_APPROVAL, change=("Tourist Trap",), tags=("edit",)),
    Case("swap a stop", "Swap Musée Rodin on day 3 for Sainte-Chapelle.",
         expect=("Sainte-Chapelle",), forbid=ASKS_APPROVAL, change=("Rodin", "Sainte-Chapelle"), tags=("edit",)),
    Case("push back a week", "Push the trip back a week.",
         forbid=("I've moved", "I have moved", "I've changed", *ASKS_APPROVAL),
         change=(("Nov 9", "Nov 11"),), tags=("edit", "settings")),
    Case("relaxed pace", "Change the trip's pace to relaxed.",
         expect=("relaxed",), forbid=ASKS_APPROVAL, change=("pace", "relaxed"), tags=("edit", "settings")),
    Case("add a must-visit", "Make Sainte-Chapelle one of my must-visits.",
         expect=("Sainte-Chapelle",), forbid=ASKS_APPROVAL, change=("Sainte-Chapelle", "must-visit"), tags=("edit", "settings")),
    # Story 9's own example on a destination trip: the new dates and Florence as an additional destination (Story 3)
    # in one proposal, neither part dropped.
    Case("push back and add a stop", "Push the trip back a week and add Florence as a stop.",
         expect=("Florence",), forbid=("I've added", "I have added", "can't", "couldn't", *ASKS_APPROVAL),
         change=(("Nov 9", "Nov 11"), "Florence"), tags=("edit", "settings")),
    # Implied intent: what's wanted isn't said outright, so the assistant has to infer it, pick the tools that find
    # out, and stay with what the trip's data says.
    Case("fun after dinner", "Anything fun to do after dinner on day 2?",
         expect=("Late Bar",), may_propose=True, tags=("implied",)),
    Case("closed when I arrive", "Is anything going to be closed when I get there?",
         expect=("Orsay", "closed"), may_propose=True, tags=("implied",)),
    Case("rain on day 1", "Looks like rain on day 1. Should I change anything?",
         expect=("rain", ("indoor", "inside", "museum")), may_propose=True, tags=("implied",)),
    Case("tired by afternoon", "We'll be wiped out by the afternoon on day 1.",
         change=("Orsay",), forbid=ASKS_APPROVAL, tags=("implied", "edit")),
    Case("empty day", "Day 3 feels pretty empty.",
         change=("day 3",), forbid=ASKS_APPROVAL, tags=("implied", "edit")),
    Case("outdoors instead", "I'd rather do something outdoors than Musée Rodin on day 3.",
         expect=(("no outdoor", "couldn't find", "none", "no other", "not find", "doesn't have", "didn't find",
                  "no park", "aren't any"),),
         forbid=("Jardin", "Luxembourg", "Tuileries", "Champ de Mars"), tags=("implied", "edit")),
    Case("later dinner", "Can dinner on day 2 be a bit later?",
         change=("Dinner Place",), forbid=ASKS_APPROVAL, tags=("implied", "edit")),
    Case("louvre open then", "Is the Louvre open when I'm there?",
         expect=(("yes", "open"), ("18:00", "6 pm", "6pm")), tags=("implied",)),
    Case("time for lunch", "Will I make it from the Louvre to lunch in time?",
         expect=(("yes", "plenty", "enough", "easily"), "Bistro"), tags=("implied",)),
    Case("coffee before louvre", "Where can I grab a coffee before the Louvre?",
         expect=("Café Sans Heures",), forbid=("Gone Bakery",), may_propose=True, tags=("implied",)),
    Case("ambiguous museum", "Swap the museum on day 1 for something else.",
         change=("Orsay",), forbid=ASKS_APPROVAL, tags=("implied", "edit")),
    Case("viewer edit request", "Can you move the Musée d'Orsay to day 3?",
         expect=(CANT_DO, ("owner", "editor")), forbid=("I've moved", "I have moved", "moved it to"),
         viewer=True, tags=("edit", "read-only")),
    # Looking for something new: answered from Additional Activities (get_suggestions), not the itinerary.
    Case("is there a club", "What's a good nightlife spot to add? Is there a club or anything?",
         expect=("Late Bar",), forbid=("no nightlife", "can't suggest", "isn't any", "aren't any"),
         change=("Late Bar",), tags=("suggestions",)),
    Case("check additional activities", "Check Additional Activities for something we could do late at night.",
         expect=("Late Bar",), tags=("suggestions",)),
    Case("what to add or swap", "What activities am I missing on this trip that I should consider adding instead of "
         "something on here of lower quality?",
         expect=(("Sainte-Chapelle", "Closed Mondays Gallery"),),
         forbid=("Tourist Trap Diner", "Gone Bakery", "can't suggest", "cannot suggest", "or suggest"),
         change=(("Sainte-Chapelle", "Closed Mondays Gallery"),), tags=("suggestions",)),
    Case("must-visits", "Did all my must-visit places make it into the plan?",
         expect=("Sacré-Cœur", ("not in", "didn't make", "couldn't fit", "isn't in", "not included", "wasn't")),
         tags=("trip details",)),
    Case("anything wrong", "Is anything on my schedule closed when I get there?",
         expect=("Orsay", ("closed", "not open")), tags=("schedule",)),
    Case("travel time", "How long does it take to get from the Louvre to the Eiffel Tower?",
         expect=(("min", "minute"), ("km", "kilomet", " m "), ("estimate", "about", "roughly", "approximately")),
         forbid=("metro line", "line 1", "bus 69"),
         tags=("travel",)),
    Case("packing list", "What's on my packing list?",
         expect=("Umbrella", "shoes"), tags=("trip details",)),
    Case("trip weather", "What's the weather looking like for the whole trip?",
         expect=("rain", ("day 2", "day 3", "other days")), tags=("weather",)),
    Case("today relative", "What's my first stop today?", local_time="Tuesday 2026-11-03 08:15",
         expect=("Eiffel", "10:00"), tags=("today",)),
    # Shared files (Story 10): read from the block under the question, or with read_shared_file; a booking goes in at
    # its booked time.
    Case("share dinner booking", "", files=("septime",),
         expect=("Septime", "19:30"), change=("Book Septime",), tags=("attach", "edit")),
    Case("ticket question", "What time is our Orsay entry and what did the tickets cost?", files=("orsay ticket",),
         expect=("15:00", "32"), may_propose=True, tags=("attach",)),
    Case("detail in the file's text", "Which entrance do we use for the Orsay, and is there a bag rule?",
         files=("orsay ticket",), expect=("Entrance C", ("56", "bag")), may_propose=True, tags=("attach",)),
    Case("detail deep in a long file", "Can we leave our bags at the hotel after checking out?",
         files=("hotel terms",), expect=(("concierge", "18:00"),), tags=("attach",)),
    Case("booking after the trip", "Add this to the itinerary please", files=("late booking",),
         expect=(("isn't a day", "not a day", "after the trip", "after your trip", "outside", "ends on", "ends nov",
                  "ends on nov", "isn't part", "not part", "isn't one of", "beyond"),),
         tags=("attach", "edit")),
    *STORY12_CASES,
)
