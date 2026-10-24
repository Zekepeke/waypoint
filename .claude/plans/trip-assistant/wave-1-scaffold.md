# Wave 1 — Scaffold + Groq connection (commit 1)

Goal: the package exists with its final shape; a member can create/list/read/rename/delete conversations on a
trip and send a message that streams a real Groq reply over SSE, persisted with its usage. No trip tools yet.

## Files

| Path | Contents |
|---|---|
| `trip_assistant/__init__.py` | package docstring (what lives where) |
| `trip_assistant/README.md` | short architecture note (expanded in Wave 5) |
| `llm/types.py` | `ChatMessage`, `ToolCall`, `ToolSpec`, `Usage`, LLM stream events `TextDelta` / `ToolCallsReady` / `Completed`, errors `LLMUnavailable`, `LLMBusy(retry_after_s)` |
| `llm/client.py` | `LLMClient` Protocol: `stream_chat(messages, tools, *, max_tokens, model=None) -> AsyncIterator[LLMEvent]`; `GroqLLMClient(api_key, model, fallback_model, timeout_s, max_retries=2)` |
| `llm/fake.py` | `ScriptedLLMClient(scripts)`: each call pops a scripted list of events; records `calls` (messages + tools) |
| `llm/usage.py` | `TokenBudget(tokens_per_minute)` with `ensure_available()` / `record(usage)` / `reset()`; module `token_budget`; `log_turn(...)` |
| `conversations/models.py` | `Conversation`, `StoredMessage`, `NewMessage` (pydantic, camelCase aliases) |
| `conversations/repository.py` | `ConversationStore` Protocol; `FirestoreConversationStore(db)`; `InMemoryConversationStore` (tests) |
| `context/__init__.py` | docstring: Wave 2 |
| `prompts/system.py` | `SYSTEM_RULES` v0 |
| `prompts/builder.py` | `build_messages(system, trip_context, summary, history, user_text) -> list[ChatMessage]` (fixed order) |
| `tools/registry.py` | `Tool` base (name, description, `Args` pydantic model, `read_only`, `label(args)`, `async run(args, ctx)`), `ToolContext`, `ToolResult`, `ToolRegistry` (specs, dispatch with arg validation + result cap) |
| `tools/read/__init__.py` | `READ_TOOLS: list[Tool] = []` (filled in Wave 3) |
| `tools/write/__init__.py` | docstring placeholder (Story 9) |
| `agent/events.py` | SSE event dataclasses + `encode_sse(event) -> bytes` |
| `agent/loop.py` | `run_turn(...) -> AsyncIterator[AgentEvent]`: rounds ≤ 3, parallel tool dispatch, final round without tools, deadline, budget check, `TurnResult` with messages to persist |
| `attachments/__init__.py`, `conflicts/__init__.py` | docstring placeholders (Story 10) |
| `api/schemas.py` | `ConversationOut`, `MessageOut`, `ConversationDetailOut`, `CreateConversationIn`, `RenameConversationIn`, `SendMessageIn` |
| `api/dependencies.py` | `require_trip_member(trip_id, caller, db) -> TripOut`; `get_conversation_store(db)`; `get_llm_client(settings)` (cached per settings) ; `get_tool_registry()` |
| `api/router.py` | the 6 routes from 00-decisions.md |
| `tests/conftest.py` | env defaults, no-live-HTTP guard, reset token budget + chat window, `client` fixture with overrides |
| `tests/test_conversations_api.py` | CRUD, ownership 404, non-member 403, missing trip 404, validation |
| `tests/test_messages_stream.py` | SSE order/content, persistence of turn, failure writes nothing, busy/unavailable errors, rate limit 429 |
| `tests/test_llm_client.py` | Groq client over `httpx.MockTransport`: text stream, tool-call assembly, usage, 429 → fallback, 5xx → `LLMUnavailable` |
| `tests/test_agent_loop.py` | tool round-trip with a dummy tool, max-rounds forcing a final answer, bad args → tool error result |

## Edits outside the package

- `app/config.py`: `groq_api_key`, `groq_model`, `groq_fallback_model`, `groq_timeout_s`,
  `chat_messages_per_minute=6`, `assistant_tokens_per_minute=7000`.
- `app/rate_limit.py`: `chat_window = SlidingWindow(60.0)`, `limit_chat_messages`.
- `app/tests/conftest.py`: reset `chat_window`.
- `app/errors.py`: `ConversationNotFound` (404 `CONVERSATION_NOT_FOUND`), `AssistantUnavailable` (503 `ASSISTANT_UNAVAILABLE`).
- `app/main.py`: `include_router(assistant.router)`.
- `requirements.txt`: `groq==1.7.0`, `distro==1.9.0`, `sniffio==1.3.1`.
- `.env.example`: `GROQ_MODEL`, `GROQ_FALLBACK_MODEL`, limits, comments.

## Done when

- New tests pass; existing suite unchanged (513 pass + 2 pre-existing failures).
- Manual: backend running, `curl -N -H "Authorization: Bearer $TOKEN" -X POST .../messages -d '{"content":"hi"}'`
  streams `delta` events then `done`, and the conversation shows the 2 messages afterwards.
