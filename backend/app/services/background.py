"""Work done after a request has been answered, so nobody waits for it: keeping Browse Trips' index and trip previews
up to date (services/browse_index.py) and rebuilding a traveler's Suggested for You (services/suggestions.py).

Best effort, in this process: a job that fails is logged, and what it keeps is built again the next time it's needed
or changed. Jobs for the same `key` that arrive within `delay` seconds run once, after the last (an edit and the plan
saved right after it refresh a trip's preview once, not twice).

Tests choose MODE: "off" (the default there, conftest), "inline" (run at once, to see what a job writes) or
"thread" (as in production).
"""

from __future__ import annotations

import logging
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Callable, Literal, Optional

logger = logging.getLogger(__name__)

MODE: Literal["thread", "inline", "off"] = "thread"

_executor = ThreadPoolExecutor(max_workers=4, thread_name_prefix="background")
_waiting: dict[str, threading.Timer] = {}
_lock = threading.Lock()


def _run(name: str, fn: Callable[..., Any], args: tuple[Any, ...]) -> None:
    try:
        fn(*args)
    except Exception:
        logger.exception("Background job %s failed", name)


def submit(fn: Callable[..., Any], *args: Any, key: Optional[str] = None, delay: float = 0.0) -> None:
    """Run fn(*args) after the response. With a `key`, jobs for it within `delay` seconds run once (the last one's)."""
    name = key or getattr(fn, "__name__", "job")
    if MODE == "off":
        return
    if MODE == "inline":
        _run(name, fn, args)
        return
    if key is None or delay <= 0:
        _executor.submit(_run, name, fn, args)
        return

    def fire() -> None:
        with _lock:
            _waiting.pop(key, None)
        _executor.submit(_run, name, fn, args)

    with _lock:
        if (earlier := _waiting.pop(key, None)) is not None:
            earlier.cancel()
        timer = threading.Timer(delay, fire)
        timer.daemon = True
        _waiting[key] = timer
        timer.start()
