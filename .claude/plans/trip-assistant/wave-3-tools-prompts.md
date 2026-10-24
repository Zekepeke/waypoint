# Wave 3 — Prompts + read-only tools + agent loop (commit 3)

Goal: the assistant answers Story 8 questions correctly from real data, using small tool results instead of
ingesting the whole plan.

## Tools (`trip_assistant/tools/read/`) — all `read_only = True`, results ≤ ~2,400 chars of compact JSON

| Tool | Args | Returns |
|---|---|---|
| `get_day` | `day: int ≥1` | date, weekday, stop, items (place_id, name, category, start, end, travel_min, must_visit), weather summary |
| `find_in_itinerary` | `query: str` (name or category) | matches: day, start, end, place_id, name |
| `get_place_details` | `place_id` | name, category, address, hours (text + periods summary), website, phone, summary, cost estimate + note, must_visit, scheduled day/time if any |
| `places_near` | `anchor_place_id?`, `day?`, `time? HH:MM`, `category?`, `radius_km ≤5 (default 1.5)`, `open_only (default true)` | anchor used, places: place_id, name, category, distance_km, hours text, open_at_time true/false/unknown |
| `get_weather` | `day: int` | condition, high/low °F, rain %, sunrise/sunset, is_historical_average, per-activity weather if present |
| `get_budget` | — | budget, total, remaining, status, per-category, per-day, lodging_included=false note |

Each tool has a user-facing `label(args)` for the `tool_start` event ("Checking day 2", "Finding places near the Louvre").

## Prompt (`trip_assistant/prompts/`)

- `system.py`: grounding rules from 00-decisions.md, place-link syntax, brevity, no hotel, refusal style.
- `context_block.py`: `render_trip_context(snapshot) -> str` cached by `plan_version` (trip name, type, dates,
  stops, pace, styles, must-visits, budget headline, one line per day: "Day 2 · Tue Mar 3 · Paris · 5 stops ·
  09:00 Louvre → 19:30 dinner"). Target ≤ 1.5K tokens; long trips truncate per-day lines to counts.
- `builder.py`: fixed order (rules → context → summary → last 8 messages → user). Tool specs passed separately
  in a stable order.
- Rolling summary: when messageCount > 16, summarise messages before the last 8 with the fallback model (one call,
  ≤ 200 tokens out), save to conversation `summary`/`summaryThroughSeq`.

## Agent loop additions

- Max 3 tool rounds; parallel calls (`asyncio.gather`); turn deadline ~8 s → `ASSISTANT_UNAVAILABLE` if hit
  before any text.
- Link validation: collect place_ids seen in context + tool results this turn; `[[place:id|Name]]` with unknown id
  → `Name`. Final `done.message.content` carries the cleaned text.

## Tests

Scripted LLM: tool called with right args; closed places excluded with `open_only`; unknown-hours handled;
answer for "first stop on day 3" built from `get_day(3)` result; "not in my trip" path; prompt prefix
byte-stable across two turns with same plan_version and different when plan changes; link stripping.
