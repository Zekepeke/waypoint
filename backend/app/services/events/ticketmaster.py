"""Ticketmaster Discovery API (events.json): the search, a 5-requests-a-second limit, and the normalizer that turns a
response (real, or the development fixture) into EventOut."""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from datetime import date
from typing import Any, Optional

import httpx

from app.schemas.events import EventKind, EventOut, EventPriceRange, EventVenue

logger = logging.getLogger(__name__)

EVENTS_URL = "https://app.ticketmaster.com/discovery/v2/events.json"
RADIUS_MILES = 25
PAGE_SIZE = 50
REQUESTS_PER_SECOND = 5  # Ticketmaster's documented limit per key (and 5,000 a day)

_KINDS: dict[str, EventKind] = {
    "music": "music",
    "sports": "sports",
    "arts & theatre": "arts",
    "film": "film",
    "family": "family",
}


class TicketmasterError(Exception):
    """The search failed (network, a non-200 answer, a body that isn't JSON)."""


class _RateLimit:
    """At most `per_second` requests in any second, in this process."""

    def __init__(self, per_second: int) -> None:
        self.per_second = per_second
        self.sent: deque[float] = deque()
        self.lock = asyncio.Lock()

    async def wait(self) -> None:
        async with self.lock:
            while True:
                now = time.monotonic()
                while self.sent and now - self.sent[0] >= 1.0:
                    self.sent.popleft()
                if len(self.sent) < self.per_second:
                    self.sent.append(now)
                    return
                await asyncio.sleep(1.0 - (now - self.sent[0]))


rate_limit = _RateLimit(REQUESTS_PER_SECOND)

_BASE32 = "0123456789bcdefghjkmnpqrstuvwxyz"


def geohash(lat: float, lng: float, precision: int = 9) -> str:
    """The point as a geohash (Discovery's geoPoint; latlong is deprecated)."""
    lat_range, lng_range = [-90.0, 90.0], [-180.0, 180.0]
    out, bits, bit, even = [], 0, 0, True
    while len(out) < precision:
        rng, value = (lng_range, lng) if even else (lat_range, lat)
        mid = (rng[0] + rng[1]) / 2
        if value >= mid:
            bits = (bits << 1) | 1
            rng[0] = mid
        else:
            bits <<= 1
            rng[1] = mid
        even = not even
        bit += 1
        if bit == 5:
            out.append(_BASE32[bits])
            bits, bit = 0, 0
    return "".join(out)


async def search(http: httpx.AsyncClient, api_key: str, lat: float, lng: float, day: date) -> dict[str, Any]:
    """Events within RADIUS_MILES of the point starting on `day`, local time (the raw response)."""
    params = {
        "apikey": api_key,
        "geoPoint": geohash(lat, lng),
        "radius": str(RADIUS_MILES),
        "unit": "miles",
        "localStartDateTime": f"{day.isoformat()}T00:00:00,{day.isoformat()}T23:59:59",
        "size": str(PAGE_SIZE),
        "sort": "date,asc",
    }
    await rate_limit.wait()
    try:
        res = await http.get(EVENTS_URL, params=params, timeout=8.0)
    except httpx.HTTPError as exc:
        raise TicketmasterError(f"request failed: {exc!r}") from exc
    if res.status_code != 200:
        fault = ""
        try:
            fault = str((res.json().get("fault") or {}).get("faultstring") or "")
        except ValueError:
            pass
        raise TicketmasterError(f"HTTP {res.status_code} {fault}".strip())
    try:
        body = res.json()
    except ValueError as exc:
        raise TicketmasterError("response isn't JSON") from exc
    if not isinstance(body, dict):
        raise TicketmasterError("unexpected response")
    return body


def _number(value: Any) -> Optional[float]:
    try:
        return float(value) if value is not None and value != "" else None
    except (TypeError, ValueError):
        return None


def _image(images: list[dict[str, Any]]) -> Optional[str]:
    """The widest 16:9 picture up to 1024 px (a card-sized one), else any."""
    usable = [i for i in images if i.get("url") and not i.get("fallback")] or [i for i in images if i.get("url")]
    if not usable:
        return None
    wide = [i for i in usable if i.get("ratio") == "16_9"] or usable
    fitting = [i for i in wide if (i.get("width") or 0) <= 1024] or wide
    return max(fitting, key=lambda i: i.get("width") or 0)["url"]


def _kind(classifications: list[dict[str, Any]]) -> EventKind:
    chosen = next((c for c in classifications if c.get("primary")), classifications[0] if classifications else {})
    if chosen.get("family"):
        return "family"
    segment = str(((chosen.get("segment") or {}).get("name")) or "").strip().lower()
    return _KINDS.get(segment, "other")


def _event(raw: dict[str, Any]) -> Optional[EventOut]:
    start = (raw.get("dates") or {}).get("start") or {}
    local_date = start.get("localDate")
    if not local_date or start.get("dateTBD") or start.get("dateTBA"):
        return None
    venues = ((raw.get("_embedded") or {}).get("venues")) or []
    venue = venues[0] if venues else {}
    location = venue.get("location") or {}
    lat, lng = _number(location.get("latitude")), _number(location.get("longitude"))
    if lat is None or lng is None or not venue.get("name"):
        return None  # can't be put on the map or pinned to its venue
    local_time = start.get("localTime")
    tba = bool(start.get("timeTBA") or start.get("noSpecificTime") or not local_time)
    prices = raw.get("priceRanges") or []
    price = prices[0] if prices else None
    try:
        return EventOut(
            id=str(raw["id"]),
            name=str(raw.get("name") or "").strip() or "Event",
            url=raw.get("url"),
            image=_image(raw.get("images") or []),
            venue=EventVenue(name=str(venue["name"]), lat=lat, lng=lng, place_id=venue.get("id")),
            local_date=date.fromisoformat(local_date),
            local_time=None if tba else str(local_time)[:5],
            time_tba=tba,
            timezone=(raw.get("dates") or {}).get("timezone") or venue.get("timezone"),
            classification=_kind(raw.get("classifications") or []),
            price_range=EventPriceRange(min=_number(price.get("min")), max=_number(price.get("max")),
                                        currency=price.get("currency")) if price else None,
        )
    except (KeyError, ValueError) as exc:
        logger.info("Skipped an event Ticketmaster sent that doesn't read: %r", exc)
        return None


def normalize(body: dict[str, Any], day: date) -> list[EventOut]:
    """The response's events on `day`, by start time (those without one last). Events without a date or a venue
    location are left out."""
    events = [e for e in (_event(r) for r in ((body.get("_embedded") or {}).get("events") or [])) if e is not None]
    events = [e for e in events if e.local_date == day]
    return sorted(events, key=lambda e: (e.time_tba, e.local_time or "", e.name))
