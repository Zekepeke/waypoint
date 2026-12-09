"""Per-user request limits for endpoints that spend shared third-party quota (Geoapify's 3,000 credits a day,
Mapbox, Photon's fair use), so one account or script can't use up the day's budget for everyone.

In memory, per process: right for a single backend instance. Behind several instances, each one counts on
its own, so move the counters to a shared store (e.g. Firestore or Redis) before scaling out.
"""

from __future__ import annotations

import math
import time
from collections import deque
from typing import Optional

from fastapi import Depends, Request

from app.config import Settings, get_settings
from app.dependencies import optional_profile, require_profile
from app.errors import RateLimited
from app.schemas.users import UserOut

MAX_TRACKED_KEYS = 10_000


def wait_words(seconds: float) -> str:
    """How long to wait, as a person would say it: "in a few seconds", "in about 20 seconds", "in about 3 minutes"."""
    if seconds < 10:
        return "in a few seconds"
    if seconds < 55:
        return f"in about {max(10, round(seconds / 5) * 5)} seconds"
    minutes = math.ceil(seconds / 60)
    return "in about a minute" if minutes == 1 else f"in about {minutes} minutes"


class SlidingWindow:
    """At most `limit` calls per key in any `window_s` seconds. `message` is what the caller is told when over it,
    with "{wait}" for how long until they can go again."""

    def __init__(self, window_s: float, message: str = "You're going a bit fast. Try again {wait}.") -> None:
        self.window_s = window_s
        self.message = message
        self._calls: dict[str, deque[float]] = {}

    def hit(self, key: str, limit: int, now: Optional[float] = None) -> None:
        """Count a call for this key, or raise RateLimited (saying when to try again) if it already made `limit`
        in the window."""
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
            wait = calls[len(calls) - limit] + self.window_s - now if limit > 0 else self.window_s
            raise RateLimited(self.message.format(wait=wait_words(max(0.0, wait))))
        calls.append(now)

    def reset(self) -> None:
        self._calls.clear()


places_window = SlidingWindow(60.0, "You're searching faster than we can keep up. Try again {wait}.")
photos_window = SlidingWindow(60.0)
generation_window = SlidingWindow(
    3600.0, "You've planned a lot of trips in the last hour. You can plan another {wait}.")
regeneration_window = SlidingWindow(60.0, "You're rebuilding days faster than we can keep up. Try again {wait}.")
location_window = SlidingWindow(60.0)
location_reads_window = SlidingWindow(60.0)
chat_window = SlidingWindow(60.0, "You're sending messages faster than the assistant can answer. Try again {wait}.")
upload_window = SlidingWindow(60.0, "You've shared a lot of files in the last minute. Try again {wait}.")
game_window = SlidingWindow(60.0)
booking_link_window = SlidingWindow(
    60.0, "You're opening booking links faster than we can look them up. Try again {wait}.")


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


def limit_flight_search(request: Request, caller: UserOut, settings: Settings) -> None:
    """A trip's flight search (Ignav and Duffel, and the airports near each end) counts as one place/route lookup,
    per user or, for guests, per IP. Called only when a search actually runs, not when stored flights are served."""
    places_window.hit(_client_key(request, caller), settings.places_requests_per_minute)


def limit_booking_links(
    request: Request,
    caller: UserOut = Depends(optional_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most BOOKING_LINKS_PER_MINUTE flight booking-link lookups a minute (each can be two billed Ignav calls),
    per user or, for guests, per IP."""
    booking_link_window.hit(_client_key(request, caller), settings.booking_links_per_minute)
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


def limit_day_regenerations(
    caller: UserOut = Depends(require_profile),
    settings: Settings = Depends(get_settings),
) -> UserOut:
    """At most DAY_REGENERATIONS_PER_MINUTE single-day rebuilds a minute (previews and applies together): they spend
    no paid quota, but each runs the planner on the one backend instance."""
    regeneration_window.hit(f"user:{caller.uid}", settings.day_regenerations_per_minute)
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
