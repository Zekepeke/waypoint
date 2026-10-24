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
- [~] Wave 1 — scaffold + Groq connection → **commit 1** (implemented 2026-10-23, awaiting Ryan's review)
- [ ] Wave 2 — trip data layer + audit → **commit 2** (checkpoint: stop if a new API key is needed)
- [ ] Wave 3 — prompts + read-only tools + agent loop → **commit 3**
- [ ] Wave 4 — frontend assistant panel → **commit 4**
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
