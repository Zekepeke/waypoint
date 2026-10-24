# Wave 5 — Grounding evals + hardening + docs (commit 5)

## Evals (`trip_assistant/evals/`)

- `fixtures.py`: 2–3 fixed trips (in-memory days + recs; no Firestore, no Geoapify).
- `cases.py`: ~15 cases: acceptance-criteria questions, "not in my trip" traps (asks about a place not on the
  trip), closed-place trap (museum closed Monday on a Monday day), day off-by-one ("day 1" = first date),
  unknown hours, hotel question, weather historical-average disclosure.
- `run_evals.py`: runs each case through the real agent loop against real Groq (≈30 calls; keep runs small),
  scores: expected facts present, forbidden facts absent, every `[[place:id]]` valid, latency (first token,
  total), tokens (uncached/cached). Prints a table; exit code non-zero below threshold.
  `python -m trip_assistant.evals.run_evals`

## Hardening

- Tune `ASSISTANT_TOKENS_PER_MINUTE` / `CHAT_MESSAGES_PER_MINUTE` from measured usage.
- On Groq 429: honour `retry-after` → `ASSISTANT_BUSY` with "try again in N s".
- NFR 1d (agentic actions < 4 s): record first-token and total latency from evals in the wave summary.
- Per-turn usage log line (already from Wave 1) verified useful.

## Docs

- `trip_assistant/README.md`: architecture, data flow, how Story 9 (`tools/write/`, change sets) and Story 10
  (`attachments/`, `conflicts/`) plug in, cost model, how to run evals.
- Root `AGENTS.md`: LLM provider is Groq (`openai/gpt-oss-120b`), assistant lives in `backend/trip_assistant/`,
  run evals after changing prompts/tools (like the itinerary-reviewer rule).
- `.env.example` comments final.

## Wrap-up

After commit 5 is approved: delete `.claude/plans/trip-assistant/`.
