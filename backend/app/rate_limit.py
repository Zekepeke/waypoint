"""Per-user request limits for endpoints that spend shared third-party quota (Geoapify's 3,000 credits a day,
Mapbox, Photon's fair use), so one account or script can't use up the day's budget for everyone.

In memory, per process: right for a single backend instance. Behind several instances, each one counts on
its own, so move the counters to a shared store (e.g. Firestore or Redis) before scaling out.
"""

from __future__ import annotations

import time
from collections import deque
from typing import Optional

from fastapi import Depends, Request

from app.config import Settings, get_settings
from app.dependencies import optional_profile, require_profile
from app.errors import RateLimited
from app.schemas.users import UserOut

MAX_TRACKED_KEYS = 10_000


class SlidingWindow:
    """At most `limit` calls per key in any `window_s` seconds."""

    def __init__(self, window_s: float) -> None:
        self.window_s = window_s
        self._calls: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, now: Optional[float] = None) -> None:
        """Count a call for this key, or raise RateLimited if it already made `limit` in the window."""
        now = time.monotonic() if now is None else now
        calls = self._calls.get(key)
        if calls is None:
            if len(self._calls) >= MAX_TRACKED_KEYS:  # forget the stalest keys rather than grow without bound
                stale = sorted(self._calls, key=lambda k: self._calls[k][-1] if self._calls[k] else 0.0)
                for old in stale[: MAX_TRACKED_KEYS // 10]:
                    del self._calls[old]
            calls = self._calls[key] = deque()
        while calls and now - calls[0] >= self.window_s:
            calls.popleft()
        if len(calls) >= limit:
            raise RateLimited()
        calls.append(now)

    def reset(self) -> None:
        self._calls.clear()


places_window = SlidingWindow(60.0)
photos_window = SlidingWindow(60.0)
generation_window = SlidingWindow(3600.0)
location_window = SlidingWindow(60.0)
location_reads_window = SlidingWindow(60.0)
chat_window = SlidingWindow(60.0)
upload_window = SlidingWindow(60.0)
game_window = SlidingWindow(60.0)


def _client_key(request: Request, caller: UserOut) -> str:
    if caller.uid != "guest":
        return f"user:{caller.uid}"
    return f"ip:{request.client.host if request.client else 'unknown'}"


def limit_places(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """Signed-in callers only, at most PLACES_REQUESTS_PER_MINUTE place/route lookups a minute."""
    places_window.hit(f"user:{caller.uid}", settings.places_requests_per_minute)
    return caller


def limit_places_optional(
    request: Request,
    caller: UserOut = Depends(optional_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """Same limit for routes guests may call (a shared trip's route), counted per IP for guests."""
    places_window.hit(_client_key(request, caller), settings.places_requests_per_minute)
    return caller


def limit_photos_optional(
    request: Request,
    caller: UserOut = Depends(optional_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most PHOTO_REQUESTS_PER_MINUTE place-photo lookups a minute, per user or (for guests viewing a shared
    trip) per IP. Higher than the places limit: a plan's cards each ask for one."""
    photos_window.hit(_client_key(request, caller), settings.photo_requests_per_minute)
    return caller


def limit_generation(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most GENERATIONS_PER_HOUR fresh trip generations an hour (each costs ~100-200 Geoapify credits)."""
    generation_window.hit(f"user:{caller.uid}", settings.generations_per_hour)
    return caller


def limit_location_updates(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most LOCATION_UPDATES_PER_MINUTE live location writes a minute, so a misbehaving tab can't flood Firestore."""
    location_window.hit(f"user:{caller.uid}", settings.location_updates_per_minute)
    return caller


def limit_location_reads(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most LOCATION_READS_PER_MINUTE reads of a trip's shared locations a minute (the planner polls them)."""
    location_reads_window.hit(f"user:{caller.uid}", settings.location_reads_per_minute)
    return caller


def limit_chat_messages(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most CHAT_MESSAGES_PER_MINUTE trip-assistant messages a minute: every one spends the shared Groq quota."""
    chat_window.hit(f"user:{caller.uid}", settings.chat_messages_per_minute)
    return caller


def limit_chat_uploads(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most CHAT_UPLOADS_PER_MINUTE files shared with the trip assistant a minute: reading an image or a PDF's
    bookings spends the shared Groq quota."""
    upload_window.hit(f"user:{caller.uid}", settings.chat_uploads_per_minute)
    return caller


def limit_game(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most GAME_REQUESTS_PER_MINUTE guessing-game calls a minute, so a script can't page through the place pool
    (each round's photo is fetched from Wikimedia or Mapillary on the player's behalf)."""
    game_window.hit(f"user:{caller.uid}", settings.game_requests_per_minute)
    return caller
