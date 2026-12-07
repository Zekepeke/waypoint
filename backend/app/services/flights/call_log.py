"""One log line per flight provider call and per fallback, in a fixed key=value shape so a log search can follow a
trip's flight search from the first provider call to the answer it ended with.

    flight_call provider=ignav op=round_trip route=ORD->GUA dates=2026-12-21..2026-12-25 status=200 offers=12
    flight_fallback from=ignav to=duffel route=ORD->GUA reason=no_offers
"""

from __future__ import annotations

import logging
from typing import Optional

# How much of an underlying error's message a log line keeps.
MAX_CAUSE_MESSAGE = 200

logger = logging.getLogger("app.services.flights.calls")


def route_text(origin: Optional[str], destination: Optional[str]) -> str:
    """'ORD->GUA', with '?' for a side that isn't known."""
    return f"{origin or '?'}->{destination or '?'}"


def log_call(
    provider: str,
    op: str,
    route: str,
    status: Optional[int],
    offers: int,
    *,
    dates: str = "",
    error: Optional[BaseException] = None,
) -> None:
    """A provider's HTTP call: its status (None when no response came back, e.g. a timeout) and how many offers (or,
    for a lookup, results) it gave. A failed call is logged at warning level with the error's type, the errors under
    it (the network error a client error was raised from: ConnectError, ReadTimeout, the OS error under those), and
    the host called when the error knows it."""
    parts = [f"provider={provider}", f"op={op}", f"route={route}"]
    if dates:
        parts.append(f"dates={dates}")
    parts.append(f"status={status if status is not None else '-'}")
    parts.append(f"offers={offers}")
    if error is not None:
        parts.append(f"error={type(error).__name__}")
        host = getattr(error, "host", None)
        if host:
            parts.append(f"host={host}")
        causes = cause_chain(error)
        if causes:
            parts.append(f"cause={' <- '.join(causes)}")
        logger.warning("flight_call %s", " ".join(parts))
    else:
        logger.info("flight_call %s", " ".join(parts))


def cause_chain(error: BaseException, depth: int = 3) -> list[str]:
    """The errors `error` was raised from (or while handling), outermost first, as 'Type' or 'Type: message' with the
    message quoted and cut short. Repeats (httpx re-raising httpcore's error of the same name and text) are left out."""
    chain: list[str] = []
    seen: set[int] = set()
    current = error.__cause__ or error.__context__
    while current is not None and len(chain) < depth and id(current) not in seen:
        seen.add(id(current))
        message = str(current).strip()
        if len(message) > MAX_CAUSE_MESSAGE:
            message = message[:MAX_CAUSE_MESSAGE] + "..."
        text = f"{type(current).__name__}: {message!r}" if message else type(current).__name__
        if not chain or chain[-1] != text:
            chain.append(text)
        current = current.__cause__ or current.__context__
    return chain


def log_fallback(from_step: str, to_step: str, route: str, reason: str) -> None:
    """The search moving on from one step (a provider, an airport-expansion phase) to the next, and why."""
    logger.info("flight_fallback from=%s to=%s route=%s reason=%s", from_step, to_step, route, reason)
