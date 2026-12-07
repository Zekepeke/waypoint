"""One log line per flight provider call and per fallback, in a fixed key=value shape so a log search can follow a
trip's flight search from the first provider call to the answer it ended with.

    flight_call provider=ignav op=round_trip route=ORD->GUA dates=2026-12-21..2026-12-25 status=200 offers=12
    flight_fallback from=ignav to=duffel route=ORD->GUA reason=no_offers
"""

from __future__ import annotations

import logging
from typing import Optional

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
    for a lookup, results) it gave. A failed call is logged at warning level with the error's type."""
    parts = [f"provider={provider}", f"op={op}", f"route={route}"]
    if dates:
        parts.append(f"dates={dates}")
    parts.append(f"status={status if status is not None else '-'}")
    parts.append(f"offers={offers}")
    if error is not None:
        parts.append(f"error={type(error).__name__}")
        logger.warning("flight_call %s", " ".join(parts))
    else:
        logger.info("flight_call %s", " ".join(parts))


def log_fallback(from_step: str, to_step: str, route: str, reason: str) -> None:
    """The search moving on from one step (a provider, an airport-expansion phase) to the next, and why."""
    logger.info("flight_fallback from=%s to=%s route=%s reason=%s", from_step, to_step, route, reason)
