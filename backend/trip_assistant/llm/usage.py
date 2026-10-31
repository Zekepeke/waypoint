"""Logging what each turn cost, and a token counter the eval runner paces itself with.

The app doesn't hold questions back to stay under Groq's tokens-per-minute limit: Groq's own limit applies (the
client moves to the fallback model when the main one is limited, and waits out a short limit on it), and only when
both are limited does the traveler see "busy, try again in N seconds" (llm/client.py).
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Optional

from trip_assistant.llm.types import Usage

logger = logging.getLogger("trip_assistant.usage")

WINDOW_S = 60.0


class TokenBudget:
    """Tokens that count toward the provider's limit (uncached prompt + completion), over a sliding minute. Used by
    evals/run_evals.py to space out its calls; nothing in the app waits on it."""

    def __init__(self, window_s: float = WINDOW_S) -> None:
        self.window_s = window_s
        self._spent: deque[tuple[float, int]] = deque()
        self._lock = threading.Lock()

    def spent(self, now: Optional[float] = None) -> int:
        now = time.monotonic() if now is None else now
        with self._lock:
            while self._spent and now - self._spent[0][0] >= self.window_s:
                self._spent.popleft()
            return sum(tokens for _, tokens in self._spent)

    def record(self, usage: Usage, now: Optional[float] = None) -> None:
        tokens = usage.uncached_tokens
        if tokens <= 0:
            return
        with self._lock:
            self._spent.append((time.monotonic() if now is None else now, tokens))

    def reset(self) -> None:
        with self._lock:
            self._spent.clear()


def log_turn(
    *,
    trip_id: str,
    conversation_id: str,
    model: str,
    rounds: int,
    usage: Usage,
    first_token_ms: Optional[int],
    total_ms: int,
    outcome: str,
    tools: tuple[str, ...] = (),
) -> None:
    logger.info(
        "assistant turn trip=%s conversation=%s model=%s rounds=%d tools=%s prompt=%d cached=%d (%d%%) "
        "completion=%d first_token_ms=%s total_ms=%d outcome=%s",
        trip_id,
        conversation_id,
        model,
        rounds,
        ",".join(tools) or "-",
        usage.prompt_tokens,
        usage.cached_tokens,
        100 * usage.cached_tokens // usage.prompt_tokens if usage.prompt_tokens else 0,
        usage.completion_tokens,
        first_token_ms if first_token_ms is not None else "-",
        total_ms,
        outcome,
    )
