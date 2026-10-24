"""Check whether the provider is caching prompts for this account. It spends about 4,500 tokens of the shared quota.

    cd backend && source .venv/bin/activate
    python -m trip_assistant.llm.cache_check

This sends the same ~1,500-token prompt three times, a few seconds apart, through the assistant's own client, and
prints how many prompt tokens came back as cached. On 2026-10-23 the free tier reported none (Groq didn't even
return the cached-tokens field), so the prompt is built to be cache-ready rather than relying on it. Rerun this
after a plan change.
"""

from __future__ import annotations

import asyncio
import time

from app.config import get_settings
from trip_assistant.llm.client import GroqLLMClient
from trip_assistant.llm.types import ChatMessage, Completed

REPEATS = 3
GAP_S = 5.0


def _probe_prompt() -> list[ChatMessage]:
    # A fresh prefix each run, so an earlier run can't make this one look cached.
    lines = [f"Reference {i}: day {i % 9 + 1}, stop {i}, opens {8 + i % 10}:00, closes {17 + i % 6}:00." for i in range(60)]
    system = f"[cache check {time.time():.0f}] Reply with one word.\n" + "\n".join(lines)
    return [ChatMessage(role="system", content=system), ChatMessage(role="user", content="Say ok.")]


async def main() -> None:
    settings = get_settings()
    if not settings.groq_api_key:
        raise SystemExit("GROQ_API_KEY is not set in .env")
    client = GroqLLMClient(settings.groq_api_key, settings.groq_model, None, timeout_s=settings.groq_timeout_s)
    prompt = _probe_prompt()
    cached_total = 0
    try:
        for attempt in range(1, REPEATS + 1):
            async for event in client.stream_chat(prompt, max_tokens=8):
                if isinstance(event, Completed):
                    usage = event.usage
                    cached_total += usage.cached_tokens
                    print(f"{settings.groq_model} call {attempt}: prompt={usage.prompt_tokens} cached={usage.cached_tokens}")
            if attempt < REPEATS:
                await asyncio.sleep(GAP_S)
    finally:
        await client.aclose()
    print("Prompt caching is active." if cached_total else "No cached tokens: prompt caching isn't active for this account.")


if __name__ == "__main__":
    asyncio.run(main())
