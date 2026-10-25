# Trip assistant

A chat assistant bound to one trip. A trip member asks about their trip ("What's my first stop on day 3?") and gets
an answer grounded in the trip's stored itinerary and place data, streamed back as it's written. Conversations are
saved per trip and are private to the member who started them.

The recommendation system still builds itineraries. The model here only reads them; see the Design Document's
"How does Waypoint generate full trip plans?" for why the LLM stays out of plan generation.

## Layout

| Package | Role |
|---|---|
| `llm/` | Provider-neutral chat types, `GroqLLMClient`, `ScriptedLLMClient` (tests), the shared token budget |
| `conversations/` | `trips/{tripId}/conversations/{id}` and its `messages` subcollection (Firestore + in-memory store) |
| `context/` | The trip's stored data turned into compact facts for the prompt and tools: days, places, open/closed/unknown hours, nearby places, weather, budget. TomTom Search (`TOMTOM_API_KEY`, optional) adds hours for nearby restaurants, cafes, bars and shops, which OpenStreetMap lacks for about 4 in 5 places |
| `prompts/` | Standing rules and the fixed-order prompt assembly |
| `tools/` | The tool registry; `read/` holds the read-only tools (`get_day`, `find_in_itinerary`, `get_place_details`, `places_near`, `get_weather`, `get_budget`), `write/` is reserved for Story 9's edits |
| `agent/` | One turn: model calls, tool rounds, the SSE events streamed to the browser; place-link checking (`links.py`) and the running summary of turns the history window no longer replays (`summary.py`) |
| `attachments/`, `conflicts/` | Reserved for Story 10 |
| `api/` | Routes under `/trips/{tripId}/assistant/conversations` |

## Model and cost

The default model is Groq's `openai/gpt-oss-120b` with low reasoning effort, falling back once to
`openai/gpt-oss-20b` when the main model is rate limited. Groq counts limits per model, and the free tier allows
about 8,000 tokens a minute for the whole account. `ASSISTANT_TOKENS_PER_MINUTE` keeps the server under the limit
itself, and `CHAT_MESSAGES_PER_MINUTE` limits each user.

Every token sent counts against that limit, so the prompt is kept small on our side (`prompts/builder.py`):

- Past turns are replayed as question and answer only, without the tool calls and results behind them.
- History is a window of 4 to 7 past turns that moves 4 turns at a time.

The prompt is also cache-ready, in case the provider caches prompt prefixes. Each turn's prompt begins with exactly
the previous turn's prompt: stable parts first, `tool_choice` never changes, and questions are replayed with their
stored time stamp. When tested on 2026-10-23, Groq's free tier didn't cache at all (no cached-tokens field in
responses). `python -m trip_assistant.llm.cache_check` re-tests an account, for example after a plan change, and
each turn's log line reports its cached share.

## Running the tests

```
cd backend && source .venv/bin/activate
python -m pytest trip_assistant -q
```

The tests never call Groq. The Firestore store tests run only against the emulator:
`firebase emulators:start --only firestore`, then set `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080`.
