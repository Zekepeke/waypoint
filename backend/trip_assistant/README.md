# Trip assistant

A chat assistant bound to one trip (Story 8). A trip member asks about their trip ("What's my first stop on day 3
and when?", "What's open near where I'll be on day 2 at 7pm?") and gets an answer grounded in the trip's stored
itinerary and place data, streamed back as it's written. Conversations are saved per trip and are private to the
member who started them. On the trip page it's the **Ask about this trip** pill over the map, which opens into a
floating chat card beside Additional Activities (`frontend/src/components/assistant/`).

The recommendation system still builds itineraries. The model here only reads them; see the Design Document's
"How does Waypoint generate full trip plans?" for why the LLM stays out of plan generation.

## Layout

| Package | Role |
|---|---|
| `llm/` | Provider-neutral chat types, `GroqLLMClient`, `ScriptedLLMClient` (tests), the shared token budget, `cache_check` |
| `conversations/` | `trips/{tripId}/conversations/{id}` and its `messages` subcollection (Firestore + in-memory store) |
| `context/` | The trip's stored data as compact facts: snapshot (trip + days + plan run, `plan_version`), open/closed/unknown hours, nearby places, anchors, weather, budget, views |
| `prompts/` | Standing rules, the trip section (rendered once per `plan_version`), fixed-order prompt assembly |
| `tools/` | The registry (argument validation, result cap, read-only guard); `read/` (12 tools, below); `write/` is reserved for Story 9 |
| `agent/` | One turn (`loop.py`): model calls, up to 3 rounds of parallel tool calls, SSE events; place-link checking (`links.py`); the running summary of turns the history window no longer replays (`summary.py`) |
| `attachments/`, `conflicts/` | Reserved for Story 10 |
| `api/` | Routes under `/trips/{tripId}/assistant/conversations` (members only) |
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
| `places_near` | real places near a stop or near where the traveler is at a time, with distance and that day's hours |
| `get_suggestions` | what to add or swap: unscheduled places paired with planned stops they beat on fit |
| `get_weather` | one day, or a line per day for the whole trip |
| `get_budget` | estimated cost against the budget, by category and day |
| `get_trip_details` | settings and preferences, whether each must-visit made it in, planner notes, members and roles, who's sharing location (no positions), sharing, packing list |
| `get_route` | stops in order, the drive between them, driving days and overnight towns |
| `get_travel_time` | straight-line distance and the planner's travel estimate between two places |
| `check_schedule` | stops planned while closed, connections tighter than their travel, outdoor stops with rain likely |
| `get_flight` | the flight the trip page shows (same Duffel search), marked as a sample under a Duffel test key |

**Recommendations.** The assistant can't change the trip, but it recommends freely: `get_suggestions` returns the
places the planner found but didn't schedule and pairs each with a planned stop it beats on the planner's own fit
score (computed in code, so the model never claims an upgrade the data doesn't support), and the answer says how to
make the change on the trip page (drag from Additional Activities, drag a card, or Swap/Remove on a stop's card).

**Grounding.** The rules forbid outside knowledge about places and guessing hours, prices, times or distances;
tools say `found: false` or "not listed" instead of inventing. Hours are open/closed/unknown, never assumed open.
For places in the plan the assistant reports exactly the hours stored with the plan (what the card shows and the
schedule was built around); live TomTom lookups only add nearby places the plan doesn't have. Place mentions are
`[[place:ID|Name]]`; links whose id the trip's data or this turn's tools don't contain are reduced to plain text.

## Model and cost

Groq's `openai/gpt-oss-120b` (low reasoning effort), falling back once to `openai/gpt-oss-20b` when rate limited.
The free tier allows about 8,000 tokens a minute per model for the whole account. Each call carries ~1.6K fixed
tokens (rules ~750, tool definitions ~1,250, trip section ~100-150), so an answer needing one lookup (two calls)
costs roughly 4-5K prompt tokens, much of which Groq serves from its prompt cache when it engages (cached tokens
don't count toward the limit). Without the cache that's about two answers a minute on the main model; when it's
rate limited the client moves to the fallback model at once instead of letting the SDK wait out the limit.
`ASSISTANT_TOKENS_PER_MINUTE` keeps the server from starting turns once the minute is spent ("busy, try again in N
seconds"), and a provider 429 becomes the same message with its `retry-after`.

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
about 160 m), so in planning it fills a few percent of a big city's places. Costs are estimates; there's no hotel on
a trip yet (Story 2), so "near my hotel" gets an honest "no hotel saved". Distances are straight-line.

## Evals

```
cd backend && source .venv/bin/activate
python -m trip_assistant.evals.run_evals                 # 22 cases, a few minutes (paced under the token limit)
python -m trip_assistant.evals.run_evals --only hours --json /tmp/evals.json
```

`evals/cases.py` asks about the fixed Paris trip (`tests/trip_fixtures.py`): the acceptance-criteria questions and
traps (excluded and closed places, unknown hours, a day the trip doesn't have, a hotel, outside history, an edit
request, "today"). An answer passes when every expected fact is in it, nothing forbidden is, and no unknown place
link survives. Run it after changing the prompt, the tools or the model, and put the summary line in the PR.
Latest full run (2026-10-26, gpt-oss-120b, 12 tools): 21/22, median answer 1.1 s (first token ~1.0 s), slowest
4.0 s, ~3.9K prompt tokens per answer; the miss (a place off the itinerary looked up only in the itinerary) was fixed
and passes 3/3 since.

The first run (9/16) found two real problems, now fixed: Groq rejects a whole turn when the model writes a tool call
that breaks the schema it was given (so the model now gets types only and our validation explains the
rules, and a rejected call is asked again once), and there was no way to look a place up by name.

## Stories 9 and 10

- **Edits (9):** write tools go in `tools/write/` and need `ToolRegistry(..., allow_writes=True)`; they should
  build a change set the user previews and approves (never write directly), mapped onto `apply_plan_edits` and the
  `/dates`, `/preferences`, `/budget`, `/must-visit` services. `plan_version` is the stale-proposal check until a
  real revision counter exists (plan edits don't bump any timestamp today).
- **Attachments and conflicts (10):** `attachments/` for uploads (type from content, 10 MB cap, Firebase Storage)
  read into structured items; `conflicts/` for `check_change_set()`. `context.hours.is_open_at`, `context.nearby`,
  `context.weather` and the budget view are the building blocks for its hours, weather and budget checks.

## Tests

```
cd backend && source .venv/bin/activate
python -m pytest trip_assistant -q
```

The tests never call Groq or TomTom. The Firestore store tests run only against the emulator:
`firebase emulators:start --only firestore`, then set `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080`.
