"""Keeping the assistant inside the provider's shared tokens-per-minute limit, and logging what each turn cost.

Groq's free tier gives the whole account one per-model budget (8,000 tokens a minute), so one busy user can spend
it for everyone. Like app/rate_limit.py this counts in memory per process: move it to a shared store before
running several backend instances.
"""

from __future__ import annotations

import logging
import threading
import time
from collections import deque
from typing import Optional

from trip_assistant.llm.types import LLMBusy, Usage

logger = logging.getLogger("trip_assistant.usage")

WINDOW_S = 60.0


class TokenBudget:
    """Tokens that count toward the provider's limit (uncached prompt + completion), over a sliding minute."""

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

    def ensure_available(self, limit: int, now: Optional[float] = None) -> None:
        """Raise LLMBusy when this minute's budget is already used up."""
        now = time.monotonic() if now is None else now
        if self.spent(now) < limit:
            return
        with self._lock:
            oldest = self._spent[0][0] if self._spent else now
        raise LLMBusy(retry_after_s=max(self.window_s - (now - oldest), 1.0))

    def record(self, usage: Usage, now: Optional[float] = None) -> None:
        tokens = usage.uncached_tokens
        if tokens <= 0:
            return
        with self._lock:
            self._spent.append((time.monotonic() if now is None else now, tokens))

    def reset(self) -> None:
        with self._lock:
            self._spent.clear()


token_budget = TokenBudget()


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
