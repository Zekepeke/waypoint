# Trip Assistant (Stories 8 → 10) — working plan

Temporary implementation context for building `backend/trip_assistant/` and its frontend panel.
**Untracked; never staged. Delete this folder after the final wave is committed.**

Scope right now: **Story 8 only** (read-only, grounded Q&A about one trip, conversations saved per trip).
Stories 9 (plain-language edits) and 10 (attachments + conflict warnings) get placeholder packages only.

## Files

| File | What it holds |
|---|---|
| [00-decisions.md](00-decisions.md) | Fixed decisions: name, model, data sources, Firestore schema, SSE protocol, token budget, grounding rules |
| [wave-1-scaffold.md](wave-1-scaffold.md) | Package skeleton, Groq client, conversations storage + routes, rate limit |
| [wave-2-data.md](wave-2-data.md) | Trip snapshot + assistant-facing views, hours/nearby/timezone helpers, data audit |
| [data-audit.md](data-audit.md) | Filled in during Wave 2: every Story 8 question → which stored field answers it |
| [wave-3-tools-prompts.md](wave-3-tools-prompts.md) | Read-only tools, fixed-order prompt, agent loop, link validation |
| [wave-4-frontend.md](wave-4-frontend.md) | Chat panel on `/trip-planning`, streaming client, place links |
| [wave-5-hardening.md](wave-5-hardening.md) | Grounding evals, free-tier safety net, docs, cleanup |

## Wave checklist

- [x] Wave 0 — these planning docs
- [x] Wave 1 — scaffold + Groq connection → **commit 1** (`038d898`, which also included this folder)
- [x] Wave 2 — trip data layer + audit → **commit 2** (`8a38c6b`)
- [x] Wave 3 — prompts + read-only tools + agent loop → **commit 3**
- [x] Wave 4 — frontend assistant panel → **commit 4**
- [ ] Wave 5 — evals + hardening + docs → **commit 5**, then delete this folder

## Review / commit protocol (every wave)

1. Implement the whole wave, including its tests.
2. Run: `cd backend && source .venv/bin/activate && python -m pytest trip_assistant app/tests recommendation_system/tests tests -q -p no:cacheprovider`
   (plus `npm run lint && npm run build` in `frontend/` for Wave 4).
3. Stop. Report: files changed, what each does, test output, manual checks, anything deviating from the plan.
4. Ryan reviews. Only after explicit approval: `git add <explicit paths of this wave>` → commit with message ending
   `Co-Authored-By: Claude Opus 5.5 <noreply@anthropic.com>`. Never `git add -A` / `git add .`
   (keeps `ai-log/` and `.claude/plans/` out).

## Baseline facts (recorded 2026-10-23, before Wave 1)

- Existing suite on `main`: 513 passed, 34 skipped, **2 pre-existing failures** in `app/tests/test_trips_api.py`
  (`test_get_trip_route_requires_at_least_two_stops`, `test_validate_road_trip_route`: "Event loop is closed").
  Not ours; don't count them as regressions, don't fix them in this work.
- Groq account limits (from response headers): 1,000 requests/day, **8,000 tokens/min** for `openai/gpt-oss-120b`.
  First-token latency measured at 0.43 s on a tiny prompt.
- Python 3.14 venv at `backend/.venv`; `groq==1.7.0` (released 2026-08-26) installed.

## Notes from Wave 1 (carry forward)

- Live smoke (real route + real Groq, auth/trip/Firestore faked): ~0.45–0.6 s per turn, ~390–545 prompt tokens
  over 3 turns. **Groq prompt caching is not active on this account at any size** (see 00-decisions.md "Prompt
  caching"); Ryan asked for caching → implemented the cache-ready prompt + our-side token savings instead.
- Wave 1 follow-up done 2026-10-23 at Ryan's request ("implement prompt caching before we move on"): constant
  tool_choice, Q&A-only replay, jumping history window, stored localTime, `llm/cache_check.py`, cache % in logs.
- With no itinerary in context the model correctly refused "first stop on day 2" but offered to "look up
  attractions in Paris" — added a rule: only offer lookups a tool can do, never suggest from general knowledge.
  Re-check in Wave 3/5 evals.
- Ryan asked about Temporal (2026-10-23): answered "not a fit" (sub-5 s request-scoped turns, no long-running
  durable workflows; needs a server + workers we can't host free). Revisit only if a long multi-step job appears.
- mypy (anaconda's, not in the venv): run with `--python-executable .venv/bin/python --ignore-missing-imports
  --follow-imports=silent`. Remaining errors are google-cloud-firestore stub unions (`DocumentSnapshot |
  Awaitable[...]`) and pydantic-settings env-based `Settings(...)` — same as existing app code; ignore.
- Firestore emulator works locally: `firebase emulators:start --only firestore --project demo-waypoint`, then
  `FIRESTORE_EMULATOR_HOST=127.0.0.1:8080` → `test_firestore_store.py` runs instead of skipping.
- Smoke script lives in the session scratchpad (`smoke_live.py`); recreate from wave-1 notes if needed.

## Notes from Wave 2 (carry forward)

- Built: `context/snapshot.py`, `hours.py`, `views.py`, `anchors.py`, `nearby.py`, `tomtom.py`, `weather.py`.
  Dropped `timezone.py` (plan times are local wall-clock; "now" comes from the browser's clientNow).
- Wave 3 wiring: tools need a `TripSnapshot` in ToolContext (load once per turn in the router via
  `load_trip_snapshot`), `load_places` lazily for places_near/get_place_details, a `TomTomHours` dependency
  (settings.tomtom_api_key / tomtom_requests_per_day), and `WeatherService` (app.dependencies.get_weather_service).
  Trip section = render from `views.overview(snapshot)` keyed by plan_version.
- Planner observation (not ours): the real Paris plan put L'Ambroisie (3-Michelin-star) as a $16 07:30 breakfast.
  Worth an itinerary-reviewer pass by whoever owns recommendation quality.

## Wave 2 addition (2026-10-24, Ryan: "parity between what the user sees and what the LLM says")

TomTom moved into the planner: `recommendation_system/places/tomtom.py` (client, pacing 4/s, coalescing per spot,
429 retry, daily cap shared with the assistant) + `opendata.search_nearby` fills hours for food/drink/shop searches
before scheduling (1 s grace past Geoapify). Hours written in OSM format (`format_opening_hours`, round-trip tested)
with `hoursSource="tomtom"` on Place/Recommendation/Activity; card credits "Hours from TomTom" (frontend PlaceFacts).
Assistant nearby: plan places keep their stored hours (never live-overridden); live TomTom adds only non-plan places.
Real runs: Paris 2.93 s (was 4.28), 8 TomTom requests; road trip 3.41 s (was 4.35), 14; stored places with hours
82->105 / 219->262; nothing scheduled outside known hours. First attempt hit TomTom 429s (all searches at once) ->
pacing + coalescing fixed it. Settings live in RecommenderSettings (TOMTOM_API_KEY, TOMTOM_REQUESTS_PER_DAY,
TOMTOM_HOURS_IN_PLANNING), not app/config.py. itinerary-reviewer run requested (4 trips).

### itinerary-reviewer pass (4 trips: Madrid, Santa Fe, Nashville->NOLA road trip, Kyoto) + fixes
- Fixed (ours/parity): meal open check now at arrival time incl. travel (`day_clock._open_for_meal`; Kyoto udon
  19:55-21:10 vs Mo-Su 11:00-21:00 gone); `_join_at_midnight` two-pass (no leftover 00:00 tails); `_norm` keeps any
  script; TomTom weeks with < 4 days of hours = unknown (one-off weeks like "Sa only").
- Open: TomTom coverage in planning is low (0-3% of candidates; 100 nearest results sit within ~0.16 km of a
  bubble centre in Madrid; Japan has no TomTom POIs). Better coverage needs targeted lookups for likely-scheduled
  meal/bar candidates (cost: ~10-20 requests + rate-limit time per generation). Awaiting Ryan's call.
- Pre-existing planner issues reported (not ours): meal-type fit (Botín/L'Ambroisie as 07:30 breakfasts), nightlife
  style never scheduled, sights without hours scheduled when closed, local dinner times (Madrid 18:45), office
  towers/bridges as anchors, misclassification (Civil Rights Museum = lodging), road-trip endpoint cities 0 days.

## Notes from Wave 3 (2026-10-25)

- Tools (`tools/read/`): get_day, find_in_itinerary, get_place_details, places_near, get_weather, get_budget
  (~870 tokens of specs). ToolContext carries the snapshot, today (from clientNow), WeatherService, TomTomHours and
  lazily loaded places. Trip section = `prompts/context_block.render_trip_section(snapshot)`, cached per plan_version.
- Links: `agent/links.py`; known ids = itinerary ids + ids in replayed answers + ids in this turn's tool results.
- Summary: `agent/summary.py`, refreshed only when the history window jumps, on GROQ_FALLBACK_MODEL; stored via
  `ConversationStore.update_summary` (doesn't bump updatedAt).
- **Live Groq blocked from this machine since 2026-10-25**: every call (even GET /models) returns 403 "Access
  denied. Please check your network settings." from IP 195.252.220.217 (it worked on 10-23). Network, not code or
  key. Live checks deferred: `scratchpad/live_tools.py` (real Groq + real tools over audit/paris_tt2.json).

## Notes from Wave 4 (2026-10-25)

- `src/lib/assistant.ts` (CRUD + fetch/getReader SSE stream; refusals before streaming throw ApiError),
  `src/lib/assistantFormat.ts` (pure: parseFrames, splitPlaceLinks, localNowIso), `src/components/assistant/`
  (AssistantPanel mounted only while open = fresh conversation each open; ConversationSwitcher; MessageList with
  place-link buttons; Composer, Enter sends). api.ts now exports errorFromResponse/apiUrl/authHeaders/apiRequest.
- Header "Assistant" toggle + panel only for trip members (myRole). Links: itinerary stop -> selectLocation (card
  + map pin); suggestion -> setViewingStopId preview; anything else plain text. Small screens close the panel.
- Verified: tsc, eslint (new files clean; page.tsx 7 problems before and after), `npm run build`, and the real
  backend SSE body parsed by assistantFormat under Node in 7-byte chunks (scratchpad/sse/check.mjs).
- Not verified in a browser: needs a Firebase sign-in on a real trip (and Groq is 403 from this network today).
