"""Firestore storage for the photo guessing game.

  gamePlaces/{placeId}                 the pool: name, summary, type, city, cityAliases, country, lat, lng, photoUrl,
                                       photoCredit, photoCreditUrl, streetViewImageId, rand (uniform in [0, 1), for
                                       random picks), and optionally category (a recommender category: landmark,
                                       museum, nature...; what keeps and tosses learn from, and what becomes trip
                                       styles) and cityPlaceId (the city's verified area id, osm_R..., the trip's
                                       stop; looked up by name when missing). Written by the pool script, read-only
                                       to the API. Drawing by country needs the (country, rand) index.
  users/{uid}/gameRounds/{roundId}     placeId, createdAt, and once guessed: guessedAt, guess, result; once kept or
                                       tossed: verdict ("keep" | "toss"), verdictAt
  users/{uid}/gameProgress/state       seen: the place ids this player was shown most recently, oldest first
                                       kept: the suitcase, place ids oldest first
                                       taste: {"country": {name: {keep, toss}}, "category": {name: {keep, toss}}}

Clients get no access to any of it (firestore.rules denies everything not matched): the API is the only way in, so a
round's answer can't be read before the guess. A player's rounds and progress go with their account.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional

from google.api_core.exceptions import FailedPrecondition
from google.cloud.firestore import Client as FirestoreClient
from google.cloud.firestore_v1.base_query import FieldFilter

from app.repositories.users import USERS

logger = logging.getLogger(__name__)

GAME_PLACES = "gamePlaces"
ROUNDS = "gameRounds"
PROGRESS = "gameProgress"
SEEN_CAP = 300  # how many recent places a player won't be shown again
KEPT_CAP = 100  # places a suitcase holds; keeping more lets the oldest go

# {"country": {"Morocco": {"keep": 2, "toss": 0}}, "category": {"museum": {"keep": 0, "toss": 3}}}
Taste = dict[str, dict[str, dict[str, int]]]


@dataclass(frozen=True)
class GamePlace:
    id: str
    name: str
    summary: str
    type: str
    city: str
    city_aliases: tuple[str, ...]
    country: str
    lat: float
    lng: float
    photo_url: str
    photo_credit: Optional[str]
    photo_credit_url: Optional[str]
    street_view_image_id: Optional[str]
    category: Optional[str] = None
    city_place_id: Optional[str] = None


@dataclass
class Progress:
    seen: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    taste: Taste = field(default_factory=dict)


def _to_place(place_id: str, doc: dict[str, Any]) -> Optional[GamePlace]:
    """A pool doc as a GamePlace, or None when it's missing something a round needs."""
    try:
        return GamePlace(
            id=place_id,
            name=str(doc["name"]),
            summary=str(doc.get("summary") or ""),
            type=str(doc.get("type") or ""),
            city=str(doc["city"]),
            city_aliases=tuple(str(a) for a in doc.get("cityAliases") or ()),
            country=str(doc["country"]),
            lat=float(doc["lat"]),
            lng=float(doc["lng"]),
            photo_url=str(doc["photoUrl"]),
            photo_credit=doc.get("photoCredit"),
            photo_credit_url=doc.get("photoCreditUrl"),
            street_view_image_id=doc.get("streetViewImageId"),
            category=doc.get("category") or None,
            city_place_id=doc.get("cityPlaceId") or None,
        )
    except (KeyError, TypeError, ValueError):
        return None


def now() -> datetime:
    return datetime.now(timezone.utc)


def get_place(db: FirestoreClient, place_id: str) -> Optional[GamePlace]:
    snap = db.collection(GAME_PLACES).document(place_id).get()
    return _to_place(snap.id, snap.to_dict() or {}) if snap.exists else None


def get_places(db: FirestoreClient, place_ids: list[str]) -> list[GamePlace]:
    """These pool places, in the order asked for; any no longer in the pool are left out."""
    refs = [db.collection(GAME_PLACES).document(i) for i in dict.fromkeys(place_ids)]
    found = {s.id: _to_place(s.id, s.to_dict() or {}) for s in db.get_all(refs) if s.exists} if refs else {}
    return [p for i in place_ids if (p := found.get(i)) is not None]


def random_places(db: FirestoreClient, start: float, limit: int, country: Optional[str] = None) -> list[GamePlace]:
    """Up to `limit` pool places from a random point: those whose rand is at or after `start`, then wrapping around
    to the lowest ones. One indexed range query, so a pick reads `limit` docs however big the pool is. With
    `country`, only that country's places."""
    col = db.collection(GAME_PLACES)
    if country is not None:
        col = col.where(filter=FieldFilter("country", "==", country))  # type: ignore[assignment]
    try:
        snaps = list(col.where(filter=FieldFilter("rand", ">=", start)).order_by("rand").limit(limit).stream())
        if len(snaps) < limit:
            snaps += list(col.where(filter=FieldFilter("rand", "<", start)).order_by("rand")
                          .limit(limit - len(snaps)).stream())
    except FailedPrecondition:
        if country is None:
            raise
        # The (country, rand) index isn't deployed (firestore.indexes.json): no draw by country, the caller draws
        # from the whole pool instead. Rounds still lean by kind and country through the weights.
        logger.warning("gamePlaces (country, rand) index missing: drawing from the whole pool")
        return []
    places = (_to_place(s.id, s.to_dict() or {}) for s in snaps)
    return [p for p in places if p is not None]


def _user(db: FirestoreClient, uid: str):  # type: ignore[no-untyped-def]
    return db.collection(USERS).document(uid)


def round_ref(db: FirestoreClient, uid: str, round_id: str):  # type: ignore[no-untyped-def]
    return _user(db, uid).collection(ROUNDS).document(round_id)


def progress_ref(db: FirestoreClient, uid: str):  # type: ignore[no-untyped-def]
    return _user(db, uid).collection(PROGRESS).document("state")


def to_progress(doc: Optional[dict[str, Any]]) -> Progress:
    doc = doc or {}
    taste = doc.get("taste")
    return Progress(seen=list(doc.get("seen") or []), kept=list(doc.get("kept") or []),
                    taste=taste if isinstance(taste, dict) else {})


def load_progress(db: FirestoreClient, uid: str) -> Progress:
    snap = progress_ref(db, uid).get()
    return to_progress(snap.to_dict() if snap.exists else None)


def load_seen(db: FirestoreClient, uid: str) -> list[str]:
    return load_progress(db, uid).seen


def create_round(db: FirestoreClient, uid: str, place_id: str, seen: list[str]) -> str:
    """Save a new round for this place and add the place to the player's recently seen. Returns the round id."""
    ref = _user(db, uid).collection(ROUNDS).document()
    batch = db.batch()
    batch.set(ref, {"placeId": place_id, "createdAt": now()})
    batch.set(progress_ref(db, uid), {"seen": ([s for s in seen if s != place_id] + [place_id])[-SEEN_CAP:]},
              merge=True)  # the suitcase and taste live in the same doc
    batch.commit()
    return ref.id


def delete_for_user(db: FirestoreClient, uid: str) -> None:
    """A player's rounds and progress, for account deletion. Missing ones are a no-op, so it's safe to retry."""
    for name in (ROUNDS, PROGRESS):
        db.recursive_delete(_user(db, uid).collection(name))
