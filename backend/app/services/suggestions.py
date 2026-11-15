"""Suggested for You, kept per traveler: SUGGESTED_COUNT trips worked out once, stored with what their cards show, and
read back on each visit in one read (no reads of the trips themselves).

  forYou/{uid}    uid, username, items: [{trip: its card, as the browse index keeps it, reason}], why, builtAt, stale

Linked to the traveler by their uid (the document's id, which never changes) and their username (kept with it). It's
built (services/browse.py ranks the shared listing) in the background, never while the traveler waits, whenever
what it's ranked from changes: their profile (preferences or username), a trip they create, copy, join, leave or
delete (mark_stale). A visit reads whatever is stored; one that finds it stale or older than MAX_AGE starts a rebuild
in the background and shows the stored list meanwhile. Only a traveler with none stored yet waits for it to be built.
A trip unlisted since it was stored is left out (checked against the listing this process already has, free).

Signed out, everyone gets the same few curated trips, from the shared listing. Backend only: Firestore rules give
clients no access.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories import trips as trips_repo
from app.schemas.trips import BrowseTripOut, TripOut
from app.schemas.users import UserOut
from app.services import background, browse

logger = logging.getLogger(__name__)

FOR_YOU = "forYou"
# Bumped when what's stored changes (the reasons' wording, say): a list stored before is built again.
FORMAT = 7  # 7: matched by what trips cost all in (flights and places to stay included)
SUGGESTED_COUNT = 10
MAX_AGE = timedelta(hours=24)
# Fewer than this still listed (others were unlisted or deleted since): build the list again.
MIN_KEEP = 6


def _ref(db: FirestoreClient, uid: str):  # type: ignore[no-untyped-def]
    return db.collection(FOR_YOU).document(uid)


def _rebuild(db: FirestoreClient, uid: str) -> None:
    from app.repositories import users as users_repo

    user = users_repo.get_user(db, uid)
    if user is not None:
        _build(db, user, datetime.now(timezone.utc))


def mark_stale(db: FirestoreClient, uids: Iterable[str]) -> None:
    """What these travelers' suggestions are ranked from changed: marked stale, and built again in the background
    (nobody waits). Best effort: a missed mark only means the old list shows until MAX_AGE."""
    for uid in {u for u in uids if u and u != "guest"}:
        try:
            _ref(db, uid).set({"stale": True}, merge=True)
        except Exception as exc:
            logger.warning("Couldn't mark %s's suggestions stale: %r", uid, exc)
        # A profile edit and a trip saved right after it rebuild the list once.
        background.submit(_rebuild, db, uid, key=f"for-you:{uid}", delay=2.0)


def members_of(trip: TripOut) -> list[str]:
    return list(trip.trip_members)


def _build(db: FirestoreClient, caller: UserOut, now: datetime) -> tuple[list[tuple[BrowseTripOut, str]], Optional[str]]:
    trips = browse.listing(db)
    taste = browse.taste_of(caller, trips_repo.list_user_trips(db, caller.uid))
    picks = browse.suggest(trips, taste)[:SUGGESTED_COUNT] if taste.has_any() else []
    why: Optional[str] = None
    if not picks:
        why = "no_match" if taste.has_any() else "no_taste"
        picks = browse.starters(trips, taste)
    elif len(picks) < SUGGESTED_COUNT:
        # Fewer matches than the list holds: topped up with the team's trips and the newest community ones, so a
        # traveler with narrow tastes still sees a full list (each says why it's there).
        picks += browse.starters(trips, taste, SUGGESTED_COUNT - len(picks), frozenset(t.id for t, _ in picks))
    from app.services.browse_index import card_of

    try:
        _ref(db, caller.uid).set({
            "uid": caller.uid,
            "username": caller.username,
            "items": [{"trip": card_of(t), "reason": r} for t, r in picks],
            "why": why,
            "builtAt": now,
            "stale": False,
            "format": FORMAT,
        })
    except Exception as exc:  # still answered; built again next time
        logger.warning("Couldn't store %s's suggestions: %r", caller.uid, exc)
    return picks, why


def _stored(doc: dict[str, Any]) -> Optional[list[tuple[BrowseTripOut, str]]]:
    """The stored list's trips, in order, from their stored cards (no reads), less any this process's listing shows
    unlisted since; None when too few are left to show."""
    items = [i for i in doc.get("items") or [] if isinstance(i, dict) and isinstance(i.get("trip"), dict)]
    listed = browse.cached_ids()
    kept: list[tuple[BrowseTripOut, str]] = []
    for item in items:
        try:
            trip = BrowseTripOut.model_validate(item["trip"])
        except Exception:
            continue
        if listed is not None and trip.id not in listed:
            continue  # unlisted, made private or deleted since
        kept.append((trip, str(item.get("reason") or "")))
    if len(kept) < len(items) and len(kept) < MIN_KEEP:
        return None
    return kept


def suggestions_for(db: FirestoreClient, caller: Optional[UserOut], q: str = "",
                    now: Optional[datetime] = None) -> browse.SuggestedPage:
    """The traveler's suggested trips (at most SUGGESTED_COUNT) and why there are none of their own, if so; the search
    narrows them. Built only when needed (see the module docstring)."""
    now = now or datetime.now(timezone.utc)
    if caller is None or not caller.uid or caller.uid == "guest":
        picks, why = browse.starters(browse.listing(db), None), "signed_out"
    else:
        snap = _ref(db, caller.uid).get()
        doc = (snap.to_dict() or {}) if snap.exists else None
        usable = doc is not None and doc.get("format") == FORMAT
        stored = _stored(doc) if usable and doc is not None else None
        if stored is None:  # none to show yet: the one time a traveler waits for it
            picks, why = _build(db, caller, now)
        else:
            picks, why = stored, doc.get("why") if doc else None
            built = doc.get("builtAt") if doc else None
            if doc and (doc.get("stale") or not isinstance(built, datetime) or now - built > MAX_AGE):
                # Shown as stored; the new list is ready for the next visit.
                background.submit(_build, db, caller, now, key=f"for-you:{caller.uid}", delay=0.5)
    picks = _as_listed_now(db, picks)
    picks = [(t, r) for t, r in picks if browse._matches_search(t, q)]
    return browse.SuggestedPage(picks, None, why)  # type: ignore[arg-type]


def _as_listed_now(db: FirestoreClient, picks: list[tuple[BrowseTripOut, str]]) -> list[tuple[BrowseTripOut, str]]:
    """Each pick's card as Browse Trips shows it now (its price, rating, name and photo, which may have changed since
    the list was stored), from the shared listing: in memory, or a few reads every few minutes for everyone. A pick
    the listing doesn't have (not read yet, or it fell back) keeps its stored card."""
    try:
        current = {t.id: t for t in browse.listing(db)}
    except Exception as exc:  # shown as stored
        logger.warning("Couldn't read the listing for suggestions' cards: %r", exc)
        return picks
    return [(current.get(t.id, t), r) for t, r in picks]
