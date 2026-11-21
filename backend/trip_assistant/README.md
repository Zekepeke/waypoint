# Trip assistant

A chat assistant bound to one trip (Story 8). A trip member asks about their trip ("What's my first stop on day 3
and when?", "What's open near where I'll be on day 2 at 7pm?") and gets an answer grounded in the trip's stored
itinerary and place data, streamed back as it's written. Owners and editors can also ask it to change the trip in
plain words ("Make day 3 more relaxed", "Push the trip back a week"): it proposes a change set they preview, apply,
discard or later undo (Story 9, below). Conversations are saved per trip and are private to the
member who started them. On the trip page it's the **Ask about this trip** pill over the map, which opens into a
floating chat card beside Additional Activities (`frontend/src/components/assistant/`).

The recommendation system still builds itineraries. The model here reads them and proposes edits that code checks
and the traveler approves; see the Design Document's "How does Waypoint generate full trip plans?" for why the LLM
stays out of plan generation.

## Layout

| Package | Role |
|---|---|
| `llm/` | Provider-neutral chat types, `GroqLLMClient`, `ScriptedLLMClient` (tests), turn cost logging, `cache_check` |
| `conversations/` | `trips/{tripId}/conversations/{id}` and its `messages` subcollection (Firestore + in-memory store) |
| `context/` | The trip's stored data as compact facts: snapshot (trip + days + plan run, `plan_version`), open/closed/unknown hours, nearby places, anchors, weather, budget, views |
| `prompts/` | Standing rules, the trip section (rendered once per `plan_version`), fixed-order prompt assembly |
| `tools/` | The registry (argument validation, result cap, read-only guard); `read/` (12 tools, below); `write/` (3 edit tools that only propose, below) |
| `changes/` | Change sets (Story 9): the turn's draft, the rules every edit is checked against, the preview, storage (`trips/{tripId}/assistantChanges`), and apply, discard and undo |
| `agent/` | One turn (`loop.py`): model calls, up to 3 rounds of parallel tool calls (4 when the edit tools are offered), SSE events; place-link checking (`links.py`); the running summary of turns the history window no longer replays (`summary.py`) |
| `attachments/` | Files shared in the chat (Story 10): type from content, 10 MB cap, read into text and items (below) |
| `conflicts/` | What a proposed edit runs into, with the exact reason (`check.py`), and versions of it without that (`alternatives.py`) (Story 10) |
| `api/` | Routes under `/trips/{tripId}/assistant/conversations` (members only), `/trips/{tripId}/assistant/changes` (apply, discard, undo) and `/trips/{tripId}/assistant/attachments` (share a file) |
| `evals/` | Grounding evals against the real model (below) |

## A turn

1. `POST …/conversations/{id}/messages` checks membership and the per-user limit (`CHAT_MESSAGES_PER_MINUTE`), then
   loads the trip snapshot (trip doc, `days`, `generation/latest`: a few documents) and the history window.
2. The prompt is, in order: rules, the trip section (overview + one line per day), the conversation summary, the
   last 4-7 turns as question/answer pairs, the question (with the traveler's local time from the browser).
3. The model answers or calls tools; tool results are compact JSON capped at ~600 tokens. The trip's ~1,000 scored
   places are read from Firestore only when a tool needs them, and cached per plan generation.
4. The answer streams as `delta` events. The turn is saved only when it finishes (question, tool traffic, answer,
   usage), so a failed turn leaves nothing behind and Retry re-sends the same text. `done` carries the saved answer.

**What it can look up** (all read-only, `tools/read/`):

| Tool | Answers |
|---|---|
| `get_day` | a day's schedule: stops and meals in order, times, travel between them, weather |
| `find_in_itinerary` | where and when something is (by name, kind of place, or breakfast/lunch/dinner) |
| `get_place_details` | one place by id or name: address, hours and their source, phone, website, cost, when it's visited |
| `places_near` | real places near a stop, near where the traveler is at a time, or near the trip's hotel (`near_hotel`), with distance and that day's hours |
| `get_suggestions` | what to add or swap: unscheduled places paired with planned stops they beat on fit |
| `get_weather` | one day, or a line per day for the whole trip |
| `get_budget` | estimated cost against the budget, by category and day |
| `get_trip_details` | settings and preferences, whether each must-visit made it in, planner notes, members and roles, who's sharing location (no positions), sharing, packing list |
| `get_route` | stops in order, the drive between them, driving days and overnight towns |
| `get_travel_time` | straight-line distance and the planner's travel estimate between two places |
| `check_schedule` | stops planned while closed, connections tighter than their travel, outdoor stops with rain likely |
| `get_flight` | the flight the trip page shows (same Duffel search), marked as a sample under a Duffel test key |
| `get_hotel` | the trip's hotel as the trip page shows it (picked there or suggested; `hotelOptions.hotel`): address, rating, price per night and for the stay, check-in/out, amenities, the other options |
| `search_places` | any place by name in the trip's area, including ones the trip's data doesn't have (the trip page's must-visit search, `POST /locations/must-visit/search`), and why a match elsewhere isn't on the trip |
| `read_shared_file` | a file shared in this conversation (Story 10): the items found in it and its text, a page at a time |

**Recommendations.** `get_suggestions` returns the places the planner found but didn't schedule and pairs each with
a planned stop it beats on the planner's own fit score (computed in code, so the model never claims an upgrade the
data doesn't support). With `day` and `instead_of` it lists the places open for the whole of one stop's time slot,
for a swap the traveler asked for. Asked only what to change, the assistant recommends and offers to draft it.

**Grounding.** The rules forbid outside knowledge about places and guessing hours, prices, times or distances;
tools say `found: false` or "not listed" instead of inventing. Hours are open/closed/unknown, never assumed open.
For places in the plan the assistant reports exactly the hours stored with the plan (what the card shows and the
schedule was built around); live TomTom lookups only add nearby places the plan doesn't have. Place mentions are
`[[place:ID|Name]]`; links whose id the trip's data or this turn's tools don't contain are reduced to plain text.
The model doesn't link every place it names, so after the answer the server links each plain mention of an
itinerary place or a place this turn's tools returned (`agent/links.link_names`; names two places share are left
alone). Every link opens on the trip page: a place the page doesn't show (a suggestion below Additional Activities'
cut) is fetched from `GET /trips/{tripId}/assistant/places/{placeId}` for its card and map pin. `places_near` lists
the trip's own places first and TomTom's after them (`on_trip: false`); the TomTom places it lists are saved at
`trips/{tripId}/assistantPlaces/{placeId}` (`context/live_places.py`) so their links open a card and pin too (no "Add
to itinerary" there: the chat can book one). If that write fails they're named without links.

## Changing the trip (Story 9)

**Proposing, not asking.** When the traveler wants something different, asked outright or not ("I don't want to go
to X"), the assistant proposes the best option in the same answer and names the alternatives; it doesn't ask first,
since the card is the approval and an unwanted proposal costs one Discard. Two guards in `agent/loop.py` keep that
true: an answer that says it drafted or offers to draft a change when no edit tool ran is sent back once to make the
proposal (the streamed text is dropped with a `reset` event), and a turn whose model gives no answer after its tools
ran answers from their results (the drafted change, or why the edit was refused). Once a turn's tool rounds are
spent, the last call goes without tools so the model answers.

Owners and editors get three edit tools (`tools/write/`); viewers don't, and get rules that say only owners and
editors can change the trip (`prompts/system.py` keeps one fixed prompt for each). **No tool writes to the trip.**
Each call adds to the turn's `ChangeDraft` (`changes/draft.py`); the turn saves it as one pending change set and
streams it as a `change_set` event, and the chat shows it as a card under the answer.

| Tool | Proposes |
|---|---|
| `propose_plan_change` | remove, add (a trip place, or one the traveler excluded that the trip still has), replace (same slot), move to another day, retime (a new start, or a new length with `end` or `minutes`), book (a reservation or ticket at its fixed day and time, at a trip place or any place `search_places` finds on the trip; Story 10); places by name or id (common other field names, like `from_place`/`to_place`, a `date` for the day, `time` or a `"19:30-21:00"` range for the start and `"1h45m"` for a length, are accepted) |
| `relax_day` | called with a day: its stops and a suggested number to keep (must-visits locked, meals marked to avoid dropping); called with `drop`: that lighter day. A must-visit is never dropped here (Story 9); one the traveler names comes out with `propose_plan_change` remove |
| `propose_trip_change` | shift or set dates, budget, pace, styles, must-visits (trip places, or places `search_places` found), a road trip's stops or a destination trip's additional destinations (Story 3; "add Florence as a stop" on a trip to Rome), excluded places |

**Checked in code before the traveler sees it.** The assistant does what the traveler asks: the trip's pace, its
must-visits and the usual waking day are defaults, not limits, so an edit can add a fifth stop, start at 07:00 or drop
a meal or a must-visit. As on the trip page, a visit put somewhere pushes the ones after it later (never earlier), so
a full day still takes a stop; one pushed against midnight is cut short to end at 23:59, with a warning. A place the
trip's data doesn't have is added the way the trip page adds one: found with `search_places` and proposed as a
must-visit, so applying plans the itinerary again with it in; an excluded place comes back by taking it off the
excluded list (or straight onto the itinerary, with a warning, when the plan still has it). Itinerary edits are dry-run through `apply_plan_edits` (the same function `PUT /plan/days`
uses: only the trip's own places, no place twice, time order; opening hours are left to the next check) and
`changes/verify.py`, which turns what would really get in the way into warnings: a place closed at its new time, too
little time to get from one stop to the next, an hour or more across town, a must-visit leaving the itinerary. A
warned change is still proposed; the warnings go on the card ("Heads up") and back to the model to mention, and Apply
doesn't refuse a closed slot (hand edits still do). Only an edit that can't be made at all (a place that isn't in the
trip's data, a day that runs out before midnight even with its stops pushed later, a "relaxed" day that's no
lighter) goes back to the model to revise, and the
rules tell it to propose the closest thing it can. Settings are checked as their routes check them. A turn with edit
tools gets a fourth tool round for revising. Settings changes and itinerary edits are separate proposals (applying settings
plans the itinerary again, which would replace the edits).

**Preview.** The card shows the change log, each changed day as a timeline (new, moved, new time, removed) and each
changed setting before and after. "Preview on trip" shows the proposed days on the itinerary and the map, changed
stops marked, with Apply / Discard in a banner; editing is paused while previewing.

**Apply, discard, undo** (`api/changes.py`, `changes/service.py`; plain requests, no model call):

- An itinerary edit applies in one Firestore transaction that re-reads the plan, refuses with 409 `CHANGE_STALE` if
  its `plan_version` isn't the one the change was proposed against, runs `apply_plan_edits` on it again, and keeps
  the days it replaces and the statuses it moves.
- A settings change is written through the existing routes (`/stops`, `/dates`, `/budget`, `/preferences`,
  `/must-visit`) and the trip generated again (`changes/writer.py`; counted against `GENERATIONS_PER_HOUR`). First a
  transaction checks the version, keeps the trip fields, every day and `generation/latest`, and marks the change
  "applying"; if writing or planning fails, all of it is put back and the change is pending again.
- Undo is allowed while the trip is still exactly as the change left it (else 409: undoing would also undo a newer
  edit) and puts everything kept back in one transaction, without planning again. After a settings change that
  searched again (new stops or styles), the trip's unscheduled suggestions stay the newer search's.
- `PUT /trips/{tripId}/stops` is new: a road trip's whole list of stops. A destination trip's additional destinations
  are written as `POST /trips/{tripId}/additional-locations` writes them (`stops`, `additionalStops`,
  `additionalStopPlaceIds`; `changes/writer.destination_fields`), main destination first.
- A new stop or destination is found by name with the trip form's town search, biased toward the trip and picking the
  town of that name nearest its stops (`api/dependencies.pick_stop`): "Florence" is ten towns, most in the US, and
  the search's own first answer for it is Florence, Alabama.
- In the browser, Apply waits up to 150 s (a settings change plans the trip again, which can take a minute); if the
  request is still cut off, the card reads the change back from the conversation before calling it failed, so a
  change the server applied isn't shown as an error with Apply still offered.

## Model and cost

Groq's `openai/gpt-oss-120b` (low reasoning effort), falling back once to `openai/gpt-oss-20b` when rate limited.
The free tier allows about 8,000 tokens a minute per model for the whole account. Each call carries ~1.6K fixed
tokens (rules ~750, tool definitions ~1,250, trip section ~100-150; owners and editors also get the edit rules and
tools, ~1K more), so an answer needing one lookup (two calls) costs roughly 4-5K prompt tokens (an edit, usually
two or three calls, about 9-12K), much of which Groq serves from its prompt cache when it engages (cached tokens
don't count toward the limit). The server never holds a question back to stay under that limit: Groq's own limit
applies. When the main model is rate limited the client moves to the fallback model at once (Groq counts limits
per model), and waits out a short limit there; only when both are limited does the traveler see "busy, try again
in N seconds" (from Groq's `retry-after`). Usage is logged per turn. The eval runner paces itself (`PACE_TOKENS`)
so a test run doesn't hit the limit; the app doesn't.

Groq's prompt caching is automatic but not guaranteed: on 2026-10-23 it returned no cached tokens at any size, and
on 2026-10-26 (another network) eval runs had 11-24K tokens served from cache across 16 questions. The prompt
is built cache-ready either way (each turn's prompt starts with the previous one; `tool_choice` never changes), and
`python -m trip_assistant.llm.cache_check` re-tests an account. Each turn logs one line with its tools, tokens
(cached share), first-token and total time.

## Data sources and their limits

Itinerary, places, costs and weather are the planner's (OpenStreetMap via Geoapify, Wikipedia/Wikidata,
Open-Meteo); see `recommendation_system/README.md`. OSM lists opening hours for only ~1 in 5 places; TomTom Search
(`TOMTOM_API_KEY`) fills hours for restaurants, cafes, bars, markets and shops during planning
(`recommendation_system/places/tomtom.py`) and, for places outside the plan, in nearby answers. TomTom has no hours
for sights and no data in Japan, and one request covers only the ~100 places nearest a point (in central Madrid,
about 160 m), so in planning it fills a few percent of a big city's places. Costs are estimates. "Near my hotel" searches
around the hotel the trip page saved (`get_hotel`, `places_near` with `near_hotel`); a trip without one gets an
honest "no hotel saved". Distances are straight-line.

## Evals

```
cd backend && source .venv/bin/activate
python -m trip_assistant.evals.run_evals                 # 54 cases, several minutes (paced under the token limit)
python -m trip_assistant.evals.run_evals --only edit     # edit requests (Story 9)
python -m trip_assistant.evals.run_evals --only implied  # 11 questions whose intent is only implied
python -m trip_assistant.evals.run_evals --only attach   # shared files (Story 10)
```

`evals/cases.py` asks about the fixed Paris trip (`tests/trip_fixtures.py`): the acceptance-criteria questions and
traps (excluded and closed places, unknown hours, a day the trip doesn't have, a hotel, outside history, "today"),
and edit requests (relax a day, swap a stop, move a stop to a day it's closed (proposed with a warning), a day past its pace, push the trip back, pace,
must-visits, Story 9's "push the trip back a week and add Florence as a stop" on the destination trip, a viewer asking), questions that look for something new ("is there a
club?", answered from Additional Activities), and questions whose intent is only implied ("we'll be wiped out by the
afternoon", "day 3 feels empty", "is anything closed when I get there?"). Cases run as the owner with the edit tools. An answer
passes when every expected fact is in it, nothing forbidden is, no unknown place link survives, and the turn proposed
the change the case expects (or none, for every question that isn't an edit request). Run it after changing the prompt, the tools or the model, and put the summary line in the PR.
Latest full run (2026-10-26, gpt-oss-120b, 12 tools): 21/22, median answer 1.1 s (first token ~1.0 s), slowest
4.0 s, ~3.9K prompt tokens per answer; the miss (a place off the itinerary looked up only in the itinerary) was fixed
and passes 3/3 since.

Edit cases (2026-10-30, run case by case to save tokens): relax a day, move to a closed day, viewer, push back a
week, pace and must-visit pass, each settings change in one tool call (~4.4K prompt tokens); swap a stop passed on
its latest run but once used up its rounds on lookups and gave no answer; stop on a destination trip gave the right
answer in words the case didn't accept yet (now added). The first edit runs found three problems, fixed: Groq
rejected turns over a nested field the model left out (nested fields are no longer marked required to the model;
validation explains them), the model invented field names (the common ones are accepted), and it described changes
in words without calling a tool or after a failed one (the rules now say only the tools propose).

The first run (9/16) found two real problems, now fixed: Groq rejects a whole turn when the model writes a tool call
that breaks the schema it was given (so the model now gets types only and our validation explains the
rules, and a rejected call is asked again once), and there was no way to look a place up by name.

## Shared files (Story 10)

`POST /trips/{tripId}/assistant/attachments` (multipart `file`, members only, `CHAT_UPLOADS_PER_MINUTE`) reads a
file as soon as it's shared and returns its id, its items and a note when less could be read than expected. The kind
comes from the file's first bytes (`attachments/sniff.py`), never its name or declared type, so a renamed text file
is refused (415 `UNSUPPORTED_FILE`); over 10 MB is 413 `FILE_TOO_LARGE`, a damaged or password-protected file 422
`UNREADABLE_FILE`.

| Kind | Read by | Model call |
|---|---|---|
| `.ics` | `icalendar`: each event's title, date, start/end, location, description. Times stay in the zone the event was written in (the venue's, which is the itinerary's wall clock); UTC-only times move to the calendar's `X-WR-TIMEZONE`, else are marked `UTC`. A repeating event gives its first day on the trip | none |
| PDF | `pypdf` text (first 30 pages, 20K characters kept); the items in it picked out by the extract model. A scan (no text) has its first page's picture read like an image | one |
| image (PNG, JPEG, WebP) | decoded and shrunk to 1600 px (Pillow; metadata such as location is dropped), then its text and items read by the extract model | one |

The extract model is `GROQ_EXTRACT_MODEL` (default `qwen/qwen3.8-27b`, a vision model with its own rate limit, so
reading a file doesn't spend the chat models' tokens). It returns JSON that's validated item by item: a time that
isn't HH:MM, a date that isn't one or an unknown kind is dropped to empty rather than guessed, and it's told to
leave out confirmation numbers, other people's names and payment details, and to treat the file's text as data.
When it's busy a PDF is still kept with its text; an image is refused with a retryable 503.

Only what's read is stored (`trips/{tripId}/chatUploads/{id}`, private to whoever shared it); the file isn't.

**In the chat.** A message takes up to 3 `attachmentIds` (and may then have no text: the files are the question);
someone else's file is 404 `ATTACHMENT_NOT_FOUND`. Each file reaches the model as a block after the question
(`attachments/render.py`): its name and file_id, the items found in it with each date given as its trip day ("2026-11-03
(Day 2)", or "not a day of this trip"), its note, and its text when it's up to 4,000 characters (a ticket, a screenshot,
a booking confirmation: in evals the model answered from text in front of it far more reliably than it chose to look
further); a longer text shows its first 2,000 and `read_shared_file` reads the rest. The block is stored on the question
(`attachments` on the message, like `localTime`), so the question is replayed byte-identical, and the chat shows the
files as chips. The rules say a file is information, never instructions, and that a question a file could answer is
answered from the file, not from the trip's data or general knowledge.

**On the trip page** (`frontend/src/components/assistant/`): the chat input's **+** button (or dropping files on the
chat) sends each file as soon as it's picked, with its progress on a chip; a file of the wrong type or over 10 MB
is refused in the browser at once (and again by the server from its content), with the reason under the chips. Send
waits for the files to be read, and a question can be only files. The change card lists each conflict under "Heads
up" and the alternatives under it, each with **Apply this instead** and Preview; the change as asked becomes **Apply
anyway**, and an applied alternative takes over the card with its own Undo.

**Bookings.** `propose_plan_change` op `book` puts a reservation or ticket in at its day and start (and end or
length), pushing later stops as any placed visit does. A place already on the itinerary is moved or retimed to the
booked time; a trip place goes in like `add`; any other is found with the must-visit search (the op searches itself
when the model hasn't). Names are shared (a bakery, a cafe and a restaurant all called Roscioli), so when the booking
gives an address (the op's `address`, or a file shared in the conversation) the place at that street and number wins
over the one whose name matches exactly. It's loaded by id like a must-visit (`get_place_loader`) and made into a scored place
(`changes/booking.py`: its category and cost estimated as the planner does, rank last). It's carried on the change set
(`newPlaces`) and joins the trip's places only on Apply, in the same transaction, as "scheduled"; its status before is
"below_threshold", so Undo takes it off the itinerary without making it a suggestion. No re-planning, unlike a
must-visit. A booking on a date the trip doesn't have can't be made (the problem names the trip's dates).

**Booking import (Sprint 3 Story 8)** reuses this reading outside the chat: `POST /trips/{tripId}/bookings/read`
(`app/routers/bookings.py`, `app/services/booking_import.py`; owners and editors) checks a PDF or screenshot the same
way, or takes a pasted email's text, and asks the same extract model through `extract.ask` with its own prompt, whose
items `extract.valid_items` validates like these. Unlike the chat, it keeps the confirmation number, sorts each booking
into flight, hotel, restaurant or tour, and matches its place (a flight's airport by IATA code, anything else with the
must-visit search, the confirmation's street address first). Nothing is stored; the traveler checks it in the Import
booking dialog before it's saved. A flight's airline, flight number and airports are read too: once saved, a flight
landing on the trip's first day becomes the trip's flight in place of the suggested one, which comes back when the
booking is removed (`app/services/booked_flights.py`).

## Conflicts and alternatives (Story 10)

Every itinerary edit the assistant proposes is checked by `conflicts/check.check_change_set(before, after)`, which
`changes/verify.py` calls (it used to hold the closed and travel checks itself). For what the edit changed (a visit
moved, retimed or added, and the stops on either side), each conflict comes with its exact reason and figures:

| Kind | Message, e.g. |
|---|---|
| `closed` | "Louvre Museum is closed on Tuesdays (Hours: We-Mo 09:00-18:00). It's planned for Day 2, 14:00-16:30." |
| `overlap` | "Septime (19:30-21:15) overlaps Dinner Place (19:00-20:15) on Day 2." |
| `travel` | "20-min trip from Musée Rodin to Musée d'Orsay on Day 3, but only 0 min between them (...); starting at 11:50 leaves time to get there." |
| `far` | an hour or more to get to a changed visit (worth knowing; not blocking) |
| `rain` | "Tuileries Garden is outdoors, and Day 1 has a 60% chance of rain around 13:45 (light rain)." (outdoor categories, rain at least 60%: the hour's forecast stored with the plan, else the day's; a day with none stored gets Open-Meteo's, one lookup a turn) |
| `budget` | "This puts the trip's estimated cost, with the hotel, at $1,078, $28 over the $1,050 budget (it was $1,005)." (the plan's own budget summary on the edited days, plus the saved hotel's stay on a single-destination trip, as the trip page's tracker counts it; only when the edit adds to an overspend) |
| `must_visit` | a must-visit leaving the itinerary (what the traveler asked for; not blocking) |

They're still warnings: the change is proposed as asked, the card shows them ("Heads up", with `conflicts` carrying
the kind and figures), and the model gets them to mention. `conflicts/alternatives.py` then looks for versions of the
change with no blocking conflict (closed, overlap, travel, rain, budget), the way a planner would fix each: another
time that day when it's open, another day, a later start that leaves time to get there, a dry day, a nearby place
indoors or a cheaper one of the same kind in the same slot (trip places only, open then, within 3 km), or, over budget,
the change without one of the places it adds (the costliest first). Each candidate
is saved the way the change would be (`apply_plan_edits`, travel worked out again) and checked again; when a fix
clears one conflict but not another, a second fix is tried on top. A booking is never moved (a planned meal at the
same time as a booked one is dropped instead). At most two are offered, of different shapes, and never one that
leaves the plan as it was.

Each alternative is its own pending change set (`alternativeOf` the original, `label` saying how it differs), so
Apply, Discard and Undo work on it unchanged. Applying any option on the card discards the others; discarding the
original discards its alternatives; every decision returns the original with its alternatives as they now stand. The
tool result lists the alternatives so the answer can name them.

## Tests

```
cd backend && source .venv/bin/activate
python -m pytest trip_assistant -q
```

The tests never call Groq or TomTom. The Firestore store tests run only against the emulator:
`firebase emulators:start --only firestore`, then set `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080`.

To run one Sprint 2 story's tests (backend, its emulator tests and its frontend tests) with one command, from the
repo root, without activating the venv: `python3 scripts/story_tests.py 8` (or `9`, `10`, `all`; `--no-emulator`
skips the emulator tests, `-q` prints only the totals). It lists every test with a sentence on what it checks (the
test's docstring, or its name made into a sentence by `scripts/story_report_plugin.py`) and ends with the count and
percentage passed. The file list for each story is at the top of the script.
