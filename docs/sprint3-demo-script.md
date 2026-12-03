# Sprint 3 demo: Stories 10, 11 and 12 (about 15 minutes)

Story 10: events near a trip day, and pinning one.
Story 11: weather in the planner, rain swaps, and regenerating one day with settings.
Story 12: several changes in one message, reviewed as one proposal, applied and undone together.

## Before the demo (do this the day before, and again 30 minutes before)

### Environment

In the repo root `.env`:

```
TICKETMASTER_API_KEY=
EVENTS_FIXTURE=1
DEV_WEATHER_OVERRIDES=.dev-weather.json
GROQ_API_KEY=<the team key>
```

`TICKETMASTER_API_KEY` must be empty, or the fixture is ignored.
Do not set `VERCEL_ENV=production` locally: both the events fixture and the weather overrides are refused in production.

### Weather override file (Story 11)

Create `backend/.dev-weather.json` (git ignores `.dev-weather*.json`):

```json
{
  "2026-12-12": {"precipitationChance": 90, "rainyHours": [11, 12, 13, 14, 15, 16], "sunset": "17:25"}
}
```

Saturday Dec 12 is the rainy day.
The file is read again whenever it changes, so you can edit it during the demo without a restart.

### Start the app

```
cd backend && source .venv/bin/activate && uvicorn app.main:app --reload --port 8000
cd frontend && npm run dev
```

Check `http://localhost:8000/health` returns `{"status": "ok"}`.

### The demo trip

It already exists: "Barcelona demo", trip id `BelJImWgVRYScSI94uW6` (`/trip-planning?id=BelJImWgVRYScSI94uW6`), owned by the account in `.env` as `TEST_EMAIL`/`TEST_PASSWORD`, with the `TEST_EDITOR_EMAIL` account as an editor.
Both are `@example.com` addresses (no mail is ever delivered); the passwords are only in `.env`.
Its baseline for the reset script is saved.
To make another trip like it:

Create it as the demo account (owner), not a premade trip.
Premade trips opened by anyone who isn't a member show "Day N" instead of dates (Browse's privacy rule), and members only can use the assistant.

- Destination trip to Barcelona, Thursday Dec 10 to Monday Dec 14, 2026.
  Open-Meteo forecasts the day it's asked and the 15 days after it (`MAX_FORECAST_DAYS = 16`, `backend/app/services/weather.py`).
  On demo day, Friday Dec 4, that's Dec 4 to Dec 19, so every trip day (6 to 10 days out) gets a real forecast, not typical weather.
  The dates work for a demo on any day up to Dec 10 (the trip's first day); for a later demo, shift the trip forward.
- Pace moderate, styles sightseeing and food, a budget set.
- Let it generate, and check Friday Dec 11 and Saturday Dec 12 are stay days with stops.
- Invite a second account as an editor (for the 409 step).

### Tabs to have open

1. Window A (demo account): the trip page, assistant closed.
2. Window B (second account, editor, another browser profile or a private window): the same trip page.
3. A spare tab with the trip page for the fallback (below).

### Reset the demo trip

The demo changes the trip (a pinned event, a regenerated day, a renamed trip), and rehearsals leave those behind.
`scripts/reset_demo_trip.py` puts it back: its original name, no pinned items, and its days and places' statuses as saved.

Once, right after setting up the trip (or regenerating it), while it's as it should be:

```
cd backend && .venv/bin/python ../scripts/reset_demo_trip.py <TRIP_ID> --save
```

Then reset it:

- after every rehearsal, and
- right before the demo (with `--clear-chat`, so the assistant starts with no old conversations; keep the "Demo backup" conversation by rehearsing it after this reset):

```
cd backend && .venv/bin/python ../scripts/reset_demo_trip.py <TRIP_ID> --clear-chat
```

Close and reopen the trip tabs afterwards (an open page picks the change up, but a fresh load is cleaner on stage).

### Warm-up (no one watching)

Send one assistant message in a throwaway conversation (for example "What's on Friday?") so Groq and the place pool are warm.
Then delete that conversation from the switcher.

## The demo

### 1. Story 11: weather in the planner (3 minutes)

The day tabs under the trip name decide what the itinerary shows: "ALL DAYS" or one day ("DAY 3 Barcelona").

Each day has a thin sticky strip (its name, date and temperature) and a card under it with the weather, the "Events" and "Regenerate this day" buttons, the planner's reasons and the hotel.
The two buttons sit side by side on their own row under the weather, both in "ALL DAYS" and with one day selected (there, under its detailed weather and hourly forecast).

1. Select the "DAY 3 Barcelona" tab (Saturday Dec 12).
   Its weather shows Rain and a 90% chance from the override, and the planner's reason is worded under it ("Outdoor stops kept out of the rain from 11 AM to 5 PM.").
   Say: "The planner reads the forecast. Saturday is rainy, so it planned around it: outdoor stops are kept out of the rainy hours."
2. Select "ALL DAYS" before the next step, so Day 1 (Thursday) is on screen.
   (Fallback: select "DAY 1 Barcelona"; its card has the same button.)
3. On Day 1 (Thursday), use "Regenerate this day": pick Relaxed and Indoor only, Preview, then Apply, then Undo.
   Say: "One day is planned again from the trip's own places, keeping pinned items, the traveler's own stops and must-visits at their times."
4. Reload the page after the Undo, before step 2.
   (Found in rehearsal: right after this Undo the page still has the old trip version, so pinning an event says "This trip changed, try again." until a reload.)

### 2. Story 10: events near a day (2 minutes)

1. With "ALL DAYS" selected, click "Events" in Day 2's card (Friday Dec 11), under its weather: the "Events nearby" dialog opens.
   (Fallback: select the "DAY 2 Barcelona" tab; "Events" is in its card, under the detailed weather and hourly forecast.)
2. Say: "Ticketmaster hasn't approved our key yet, so this is sample data in their exact format. The code path is the same."
3. Pin one event ("Add to plan", then "Add to plan" again to confirm its times), and show it on Friday at its time and what made way for it.
   Pin a daytime one (the Family Magic Show at 11:00), so the evening concert is still free for step 3.

### 3. Story 12: one message, one proposal (5 minutes)

1. Open "Ask about this trip" and type exactly:

   > Make Saturday relaxed and indoor only, and find me a concert Friday night.

2. While it runs, point at the checklist: "Finding events Friday", "Replanning Saturday: relaxed, indoor only", "Adding (event name)", "Checking the proposal".
   Each turns from a spinner into a check.
   (AC3: a live checklist of each step.)
3. On the card, show one line per change:
   "Replan Saturday, day 3" with Relaxed and Indoor only, and the planner's reason; "Add (event)" with its time and venue and the Sample tag; the day timelines with "kept" on must-visits and pinned items.
   Say: "Nothing is saved yet. Every stop came from the trip's own places or from the event listing, and code checked it before you saw it."
   (AC1: several changes, one proposal, nothing saved. AC4: the validator ran, shown as "Checking the proposal".)
4. Click "Preview on trip" to show the changed days on the itinerary and the map, then click Apply change.
   Saturday is replanned and the concert is on Friday, in one save.
   (AC2: applied together.)
5. Click Undo on the toast ("Change applied." with Undo).
   Both days and the suggestions are back, and the pin is gone.
   (AC2: Undo returns the trip to how it was.)

### 4. Story 12: someone else changed the trip (3 minutes)

1. Window A: send the same message again. Don't apply.
2. Window B (the editor): on the same trip, remove any stop on Thursday and save (or rename the trip).
3. Window A: click Apply change.
   The card says "This trip changed since this proposal." and shows Re-propose instead of Apply.
   Say: "The proposal was made against a trip that no longer exists, so applying it is refused rather than overwriting the other person's edit."
   (AC5: 409 and Re-propose.)
4. Click Re-propose: the old card is discarded, the same message is sent again, and a new card is made against the current trip.
   Apply it to show it goes through.
5. Optional: in Window B make another edit, then click Undo in Window A: "The trip changed since, so Undo isn't available."

### 5. Wrap up (1 minute)

Say: "The model only picks tools and fills in typed arguments. Code plans the days, places the event, and checks every proposal: days you didn't mention, pinned items and must-visits kept at their times, no overlaps, and every stop from the trip's places or a real listing. If it fails the check, the model gets one chance to fix it, and anything still wrong is left out and said so on the card."

## If something goes wrong

### Groq says busy ("The assistant is busy right now")

The free tier allows about 8,000 tokens a minute per model, and one multi-step message uses about 10,000 to 15,000.

1. Wait the seconds the message says, then press Retry (the message is kept in the box).
2. If it's busy again, switch to the spare tab and open the conversation you ran during the rehearsal (conversations are saved): its card and answer are there, and if it's still pending you can Apply and Undo from it.
3. Keep talking through the card while waiting: the checklist, the lines, the kept marks.

So rehearse step 3 once in a conversation named "Demo backup" and leave its proposal pending.

### No events

Check `TICKETMASTER_API_KEY` is empty and `EVENTS_FIXTURE=1`, then restart the backend.

### "Only a day spent at a destination can be planned again"

The day asked about is a travel day or the way home; use Friday or Saturday of the demo trip.

## Acceptance criteria and where they show

| AC | Shown in |
| --- | --- |
| 1. Several changes in one message, one proposal, nothing saved before Apply | Step 3.1 to 3.3 |
| 2. Apply saves all together; Undo returns the trip to how it was | Step 3.4 and 3.5 |
| 3. A live checklist of each step | Step 3.2 |
| 4. Validator, one repair, then says what it couldn't do | Step 3.3 ("Checking the proposal") and the wrap-up; the repair is shown by the evals (`--only story12`) |
| 5. Trip changed while a proposal is open: 409 and Re-propose | Step 4 |
