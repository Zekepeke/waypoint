# Fixed decisions

Change these only with Ryan's say-so; record the change here.

## Name and place

`backend/trip_assistant/` — top-level package beside `recommendation_system/` (same shape: own `api/` router,
own `tests/`). One conversational agent bound to one trip: reads it (Story 8), edits it (9), ingests files and
checks conflicts against it (10). The sprint doc said `app/services/llm.py`; it lives at `trip_assistant/llm/` instead.

```
trip_assistant/
  llm/            provider-neutral types + Groq client + scripted fake + token budget
  conversations/  Firestore storage of conversations and messages
  context/        stored trip data -> compact, assistant-facing facts (Wave 2)
  prompts/        system rules + fixed-order prompt assembly
  tools/          registry; read/ (Story 8), write/ (Story 9 placeholder)
  agent/          the tool-calling turn loop + SSE event types
  attachments/    Story 10 placeholder
  conflicts/      Story 10 placeholder
  api/            FastAPI router, request/response schemas, dependencies
  tests/
```

## Model

- Primary `openai/gpt-oss-120b`, fallback `openai/gpt-oss-20b` (env `GROQ_MODEL`, `GROQ_FALLBACK_MODEL`).
- `reasoning_effort="low"`, `include_reasoning=False` (no reasoning text streamed or billed as output we show).
- Why not the sprint doc's `qwen/qwen3.8-27b`: it's Preview (may disappear) and costs ~5x; limits are identical
  (30 RPM / 1K RPD / 8K TPM / 200K TPD, org-wide). Qwen stays reserved for Story 10 image reading (vision).
- **Prompt caching (measured 2026-10-23): not active on this account.** 6 probe series, 295–4,573-token identical
  prompts, both gpt-oss models, 1.5–62 s apart, stream and non-stream: 0 cached, and `prompt_tokens_details` is
  absent from responses. Groq documents no tier restriction, but it isn't something we can turn on. The original
  "caching decides the model" argument therefore doesn't hold today; gpt-oss-120b is still kept (production,
  cheaper, fast, good tool use), and prompts stay cache-ready so caching helps automatically if it ever engages
  (Groq paid tier / account change). Re-test: `python -m trip_assistant.llm.cache_check`.
- Ryan asked (2026-10-23) about other providers with caching: those that cache reliably are paid and need a new
  key (OpenAI, DeepSeek, Anthropic); Cerebras has no standing free tier any more. Not switched; his call.
- 429 on the primary before any output → retry once on the fallback (separate per-model limit bucket).
- SDK: official `groq==1.7.0` (`AsyncGroq`). `stream_options` is NOT accepted by this SDK version; usage arrives
  on the last chunk in `chunk.usage` (and `chunk.x_groq.usage`). `prompt_tokens_details.cached_tokens` may be None.

## Access

- Assistant routes: trip **members only** (`caller.uid in trip.trip_members`, any role — read-only).
  Not a member → 403 `TRIP_ACCESS_DENIED`; no trip → 404 `TRIP_NOT_FOUND`. Public/link visitors get nothing.
- Conversations are **private per member**: another member's conversation id → 404 `CONVERSATION_NOT_FOUND`
  (don't leak existence).

## Firestore schema

```
trips/{tripId}/conversations/{cid}
  ownerUid: str
  title: str                      # "" until first message; then first user message, trimmed to 60 chars
  createdAt, updatedAt: timestamp
  messageCount: int               # next seq = messageCount
  turnStarts: [int]               # seq of each turn's question (history window starts at a turn boundary)
  summary: str | null             # Wave 3: summary of the turns before summaryThroughTurn
  summaryThroughTurn: int

trips/{tripId}/conversations/{cid}/messages/{mid}
  seq: int                        # 0-based, dense, ordered
  role: "user" | "assistant" | "tool"
  content: str | null
  localTime: str | null                # questions: "Saturday 2026-11-07 18:30" as shown to the model
  toolCalls: [{id, name, arguments}]   # assistant messages that called tools
  toolCallId: str | null               # tool messages
  name: str | null                     # tool messages: tool name
  usage: {promptTokens, completionTokens, cachedTokens, model, latencyMs} | null   # final assistant msg
  createdAt: timestamp
```
- Listing a member's conversations: `where ownerUid == uid`, sorted by `updatedAt` desc **in Python** (no
  composite index needed).
- A turn's messages (user, assistant tool-call msgs, tool results, final assistant) are written **together at the
  end of a successful turn** in one transaction that assigns `seq` from `messageCount`. A failed turn writes
  nothing, so Retry re-sends the same text without leaving a dangling user message.
- Deleting a trip already `recursive_delete`s the trip doc (`app/repositories/trips.py:263`) → conversations go
  with it. Deleting a conversation also uses `recursive_delete`.

## HTTP API (`prefix="/trips"`, `tags=["assistant"]`)

| Method | Path | Body | Returns |
|---|---|---|---|
| POST | `/trips/{tripId}/assistant/conversations` | `{title?}` | `ConversationOut` 201 |
| GET | `/trips/{tripId}/assistant/conversations` | | `ConversationOut[]` (mine, newest first) |
| GET | `/trips/{tripId}/assistant/conversations/{cid}` | | `{conversation, messages: MessageOut[]}` (user + assistant only) |
| PATCH | `/trips/{tripId}/assistant/conversations/{cid}` | `{title}` | `ConversationOut` |
| DELETE | `/trips/{tripId}/assistant/conversations/{cid}` | | 204 |
| POST | `/trips/{tripId}/assistant/conversations/{cid}/messages` | `{content, clientNow?}` | `text/event-stream` |

`content`: 1–2000 chars after strip. Messages route is rate limited per user (`CHAT_MESSAGES_PER_MINUTE`, default 6).

## SSE protocol (messages route)

Each event is `event: <type>\ndata: <json>\n\n`. Order: `tool_start`/`tool_end`* and `delta`* interleaved, then
exactly one of `done` | `error`.

| event | data | notes |
|---|---|---|
| `tool_start` | `{callId, name, label}` | label is user-facing, e.g. "Checking day 2" |
| `tool_end` | `{callId, name, ok}` | |
| `delta` | `{text}` | streamed answer text |
| `done` | `{message: MessageOut, usage: {promptTokens, cachedTokens, completionTokens, model, latencyMs}}` | `message.content` is authoritative (post link-validation): UI replaces the streamed text with it |
| `error` | `{code, message, retryable}` | codes: `ASSISTANT_BUSY` (rate/TPM, retryable), `ASSISTANT_UNAVAILABLE` (provider down/timeout, retryable), `ASSISTANT_ERROR` (other) |

Errors before the stream starts (auth, membership, validation, per-user rate limit) are normal JSON error
envelopes with HTTP status — the stream only opens once those pass.

## Token budget (free tier: 8K TPM shared org-wide)

- Prompt per turn target: **≤ 2.5K tokens** (assume nothing is cached); answer `max_completion_tokens` 400.
- Our-side savings (work with or without provider caching), in `prompts/builder.py`:
  - past turns replayed as question + answer only (tool calls/results dropped — the bulk of a turn's tokens);
  - history window of 4–7 past turns that jumps 4 turns at a time (`history_window_start`), via the
    conversation's `turnStarts` (seq of each turn's question) and `list_messages(from_seq=...)`.
- Cache-ready prompt (each turn's prompt starts with the previous turn's, tested in
  `test_each_prompt_starts_with_the_previous_one`): fixed order rules → tool specs → trip section → summary →
  window → question; `tool_choice` is always "auto" (changing it invalidates Groq's cache — so no forced
  `tool_choice="none"` final round: past MAX_TOOL_ROUNDS, extra calls get a "lookup limit reached" result);
  questions are replayed with their stored `localTime` stamp. Wave 2/3: trip section must be deterministic per
  `plan_version`; Wave 3 summary changes only when the window jumps.
- Our-side caches still planned: rendered trip section per `plan_version` (Wave 2), tool results per
  `(trip, plan_version, tool, args)` (Wave 3). No answer cache: answers depend on history and local time.
- In-process guard `TokenBudget(ASSISTANT_TOKENS_PER_MINUTE=7000)`: sums uncached prompt + completion tokens
  over a 60 s window; when the window is spent, new turns get `ASSISTANT_BUSY` instead of hitting Groq's 429.
- Each turn logs one line: trip, conversation, model, rounds, prompt/cached/completion tokens, first-token ms,
  total ms.

## Grounding rules (prompt + code)

1. Answer only from the trip context block and tool results of this conversation. No outside knowledge about
   places (hours, prices, ratings, "famous for") unless a tool returned it.
2. If the data doesn't contain the answer, say so plainly and say what you *can* look up.
3. Never estimate opening hours or prices. Unknown hours → "hours aren't listed". Costs are labelled estimates.
4. Day numbers are 1-based as the user sees them ("Day 1" = first date). Times are local `HH:MM`.
5. Say which anchor/day/time a nearby search used.
6. Place mentions as `[[place:<place_id>|Name]]`. Code strips any link whose id didn't appear in this turn's
   context/tool results (Wave 3).
7. No hotel exists in the data (Story 2 is Dylan's). "My hotel" → say the trip has no hotel saved; offer the
   day's stops or a named itinerary stop as the anchor. (Ryan: ignore hotels for now.)
8. Brief: lead with the answer, ≤ ~120 words unless the user asks for more.

## Known data limits (state them, don't paper over)

No ratings/reviews (`rating` always None). No live "open now" (OSM hours = a normal week, no holidays). Costs are
estimates (`costNote`). Times are naive local wall-clock (no timezone stored). If search failed at generation,
`service._build_fallback_result` produces a synthetic plan centred on the US (39.8283, -98.5795): detect and say
"this trip's plan couldn't be built from real places".
