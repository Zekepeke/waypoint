"""Suggested for You, kept per traveler: a list of SUGGESTED_COUNT trips worked out once and read back on each
visit, instead of ranking every listed trip each time.

  users/{uid}/suggestions/current    tripIds, reasons, why, builtAt, stale

It's built (services/browse.py ranks the shared listing) when there's none, when it's marked stale, or when it's
older than MAX_AGE. Marked stale (mark_stale) wherever what it's ranked from changes: the traveler's profile
preferences, a trip they create, copy or delete, a change to a trip they're on (its styles or pace), and joining or
leaving a trip. New trips other people list reach it within MAX_AGE. A read fetches just its trips (one batched get)
and leaves out any no longer listed; when too few are left, it's built again.

Only trip ids are kept, never what's in them, so editing a listed trip needs nothing here. Signed out, everyone gets
the same few curated trips, from the shared listing. Backend only: Firestore rules give clients no access.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories import trips as trips_repo
from app.repositories.trips import TRIPS
from app.repositories.users import USERS
from app.schemas.trips import BrowseTripOut, TripOut
from app.schemas.users import UserOut
from app.services import browse

logger = logging.getLogger(__name__)

SUGGESTIONS = "suggestions"
CURRENT = "current"
# Bumped when what's stored changes (the reasons' wording, say): a list stored before is built again.
FORMAT = 4  # 4: ranked by what trips spend a day too
SUGGESTED_COUNT = 10
MAX_AGE = timedelta(hours=24)
# Fewer than this still listed (others were unlisted or deleted since): build the list again.
MIN_KEEP = 6


def _ref(db: FirestoreClient, uid: str):  # type: ignore[no-untyped-def]
    return db.collection(USERS).document(uid).collection(SUGGESTIONS).document(CURRENT)


def mark_stale(db: FirestoreClient, uids: Iterable[str]) -> None:
    """These travelers' suggestions are built again on their next visit. Best effort: a missed mark only means the old
    list shows until MAX_AGE."""
    for uid in {u for u in uids if u and u != "guest"}:
        try:
            _ref(db, uid).set({"stale": True}, merge=True)
        except Exception as exc:
            logger.warning("Couldn't mark %s's suggestions stale: %r", uid, exc)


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
    try:
        _ref(db, caller.uid).set({
            "tripIds": [t.id for t, _ in picks],
            "reasons": {t.id: r for t, r in picks},
            "why": why,
            "builtAt": now,
            "stale": False,
            "format": FORMAT,
        })
    except Exception as exc:  # still answered; built again next time
        logger.warning("Couldn't store %s's suggestions: %r", caller.uid, exc)
    return picks, why


def _stored(db: FirestoreClient, doc: dict[str, Any]) -> Optional[list[tuple[BrowseTripOut, str]]]:
    """The stored list's trips that are still listed, in order; None when too few are left to show."""
    ids: list[str] = [i for i in doc.get("tripIds") or [] if isinstance(i, str)]
    reasons: dict[str, str] = doc.get("reasons") or {}
    if not ids:
        return []
    refs = [db.collection(TRIPS).document(i) for i in ids]
    snaps = {s.id: s for s in db.get_all(refs, field_paths=list(trips_repo.LIST_FIELDS)) if s.exists}
    kept: list[tuple[BrowseTripOut, str]] = []
    from app.services.trips import browse_out

    for trip_id in ids:
        snap = snaps.get(trip_id)
        data = snap.to_dict() if snap else None
        if not data or not data.get("isPublic") or not data.get("isSharedOnHomepage"):
            continue  # unlisted, made private or deleted since
        kept.append((browse_out(TripOut.model_validate({**data, "id": trip_id})), reasons.get(trip_id, "")))
    if len(kept) < len(ids) and len(kept) < MIN_KEEP:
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
        built = doc.get("builtAt") if doc else None
        fresh = (doc is not None and not doc.get("stale") and doc.get("format") == FORMAT
                 and isinstance(built, datetime) and now - built <= MAX_AGE)
        stored = _stored(db, doc) if fresh and doc is not None else None
        if stored is None:
            picks, why = _build(db, caller, now)
        else:
            picks, why = stored, doc.get("why") if doc else None
    picks = [(t, r) for t, r in picks if browse._matches_search(t, q)]
    return browse.SuggestedPage(picks, None, why)  # type: ignore[arg-type]
