"""The photo guessing game: pick each round's place, score a guess, reveal the place.

A round's place is picked at random from the pool (gamePlaces), skipping the places this player saw most recently.
A guess scores up to MAX_DISTANCE_POINTS by distance, falling off exponentially (full marks within FULL_MARKS_KM;
half at about 1,400 km; next to nothing across the world), plus CITY_BONUS when the player also names the place's
city. A round is guessed once; the reveal (name, summary, type, credit) comes with its result.

After the reveal the player keeps the place (into the suitcase) or tosses it. Each verdict is tallied by the place's
country and its category (the player's taste), and later rounds lean toward what they keep: some draws come from a
country they keep places from, and every draw prefers places whose country and kind they keep over ones they toss.
It leans, never locks: the rest of the draws are from the whole pool, and a tossed kind is shown less, not never.
"""

from __future__ import annotations

import difflib
import math
import random
import re
import unicodedata
from typing import Optional
from urllib.parse import urlsplit

import httpx
from google.cloud import firestore
from google.cloud.firestore import Client as FirestoreClient

from app.errors import (
    GamePhotoUnavailable,
    GamePoolEmpty,
    GameRoundAlreadyGuessed,
    GameRoundNotFound,
    GameRoundNotGuessed,
)
from app.repositories import game as repo
from app.repositories.game import GamePlace, Taste
from app.schemas.game import (
    GameLocation,
    GamePlaceReveal,
    GameRoundOut,
    GuessIn,
    GuessResult,
    SuitcaseOut,
    VerdictOut,
)
from recommendation_system.config.loader import get_recommender_settings
from recommendation_system.domain import LatLng
from recommendation_system.geo.distance import haversine_km
from recommendation_system.places.http import shared_http

MAX_DISTANCE_POINTS = 5000
CITY_BONUS = 1000
MAX_POINTS = MAX_DISTANCE_POINTS + CITY_BONUS
FULL_MARKS_KM = 25.0
FALLOFF_KM = 2000.0  # points = MAX * e^(-km / FALLOFF_KM)

PICK_BATCH = 20  # pool places read per random draw
PICK_DRAWS = 3  # draws before a seen place is allowed again

# Leaning toward what the player keeps. A country or kind of place weighs exp(KEEP_PULL * keeps - TOSS_PUSH * tosses),
# kept between MIN_WEIGHT and MAX_WEIGHT, so one keep makes it about 1.6x as likely and no tally rules a draw.
LEAN_SHARE = 0.5  # share of draws taken from a country the player keeps places from (once there is one)
KEEP_PULL = 0.5
TOSS_PUSH = 0.35
MIN_WEIGHT = 0.25
MAX_WEIGHT = 4.0

# A city named with a typo still counts when it's this close to the real name (difflib ratio), for names this long.
CITY_MATCH_RATIO = 0.85
CITY_FUZZY_MIN_LEN = 5

# Photos come only from the sources the pool is built from; anything else in a pool doc is refused.
PHOTO_HOSTS = ("upload.wikimedia.org", "thumb.wikimedia.org")  # Commons files, and the thumbnails it links to
PHOTO_HOST_SUFFIXES = (".fbcdn.net", ".mapillary.com")  # Mapillary's image CDN
MAX_PHOTO_BYTES = 8 * 1024 * 1024


def distance_points(km: float) -> int:
    if km <= FULL_MARKS_KM:
        return MAX_DISTANCE_POINTS
    return round(MAX_DISTANCE_POINTS * math.exp(-km / FALLOFF_KM))


def normalize_city(text: str) -> str:
    """Lower case, no accents or punctuation, single spaces, no leading "the" or "city of": "  Valparaíso!" and
    "valparaiso" compare equal."""
    text = "".join(c for c in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(c))
    text = " ".join(re.sub(r"[^\w]+", " ", text).split())
    return re.sub(r"^(the|city of) ", "", text)


def city_matches(guess: str, city: str, aliases: tuple[str, ...] = ()) -> bool:
    """Whether the named city is the place's, by its name or one of its aliases ("Rome" for "Roma"). A guess with a
    region after a comma ("Kyoto, Japan") is checked by its first part too, and a small typo is forgiven."""
    names = {normalize_city(n) for n in (city, *aliases)} - {""}
    tries = {normalize_city(guess), normalize_city(guess.split(",")[0])} - {""}
    for t in tries:
        for n in names:
            if t == n:
                return True
            if min(len(t), len(n)) >= CITY_FUZZY_MIN_LEN and \
                    difflib.SequenceMatcher(None, t, n).ratio() >= CITY_MATCH_RATIO:
                return True
    return False


def affinity(taste: Taste, dimension: str, key: Optional[str]) -> float:
    """How much the player leans toward this country or category: 1 when they've kept and tossed none of it."""
    tally = (taste.get(dimension) or {}).get(key or "") or {}
    score = KEEP_PULL * int(tally.get("keep") or 0) - TOSS_PUSH * int(tally.get("toss") or 0)
    return min(MAX_WEIGHT, max(MIN_WEIGHT, math.exp(score)))


def place_weight(place: GamePlace, taste: Taste) -> float:
    return affinity(taste, "country", place.country) * affinity(taste, "category", place.category)


def favored_country(taste: Taste, rng: random.Random) -> Optional[str]:
    """A country the player leans toward (kept more of than they tossed), the stronger the lean the likelier."""
    leans = {c: affinity(taste, "country", c) for c in sorted(taste.get("country") or {})}
    leans = {c: w for c, w in leans.items() if w > 1}
    if not leans:
        return None
    return rng.choices(list(leans), weights=list(leans.values()))[0]


def choose_place(candidates: list[GamePlace], seen: set[str], taste: Taste, rng: random.Random
                 ) -> Optional[GamePlace]:
    """One of the candidates the player hasn't seen recently, weighted toward what they keep."""
    fresh = [p for p in candidates if p.id not in seen]
    if not fresh:
        return None
    return rng.choices(fresh, weights=[place_weight(p, taste) for p in fresh])[0]


def pick_place(db: FirestoreClient, seen: list[str], rng: random.Random, taste: Optional[Taste] = None) -> GamePlace:
    """A random pool place this player hasn't seen recently, leaning toward their taste, or (once they've seen
    everything nearby in the pool's random order) any random place."""
    taste = taste or {}
    recent = set(seen)
    fallback: Optional[GamePlace] = None
    for _ in range(PICK_DRAWS):
        country = favored_country(taste, rng) if rng.random() < LEAN_SHARE else None
        candidates = repo.random_places(db, rng.random(), PICK_BATCH, country=country) if country else []
        if not candidates:  # no lean this draw, or that country's places all left the pool
            candidates = repo.random_places(db, rng.random(), PICK_BATCH)
        if not candidates:
            raise GamePoolEmpty()
        fallback = fallback or candidates[0]
        place = choose_place(candidates, recent, taste, rng)
        if place is not None:
            return place
    assert fallback is not None
    return fallback


def start_round(db: FirestoreClient, uid: str, rng: Optional[random.Random] = None) -> GameRoundOut:
    progress = repo.load_progress(db, uid)
    place = pick_place(db, progress.seen, rng or random.Random(), progress.taste)
    round_id = repo.create_round(db, uid, place.id, progress.seen)
    return GameRoundOut(round_id=round_id, photo_path=f"/game/rounds/{round_id}/photo",
                        street_view_image_id=place.street_view_image_id)


def score_guess(place: GamePlace, guess: GuessIn) -> GuessResult:
    km = haversine_km(LatLng(guess.lat, guess.lng), LatLng(place.lat, place.lng))
    points = distance_points(km)
    named = guess.city is not None
    correct = named and city_matches(guess.city or "", place.city, place.city_aliases)
    bonus = CITY_BONUS if correct else 0
    return GuessResult(
        distance_km=round(km, 1),
        distance_points=points,
        city_named=named,
        city_correct=correct,
        city_bonus=bonus,
        points=points + bonus,
        max_points=MAX_POINTS,
        place=reveal(place),
    )


def reveal(place: GamePlace) -> GamePlaceReveal:
    return GamePlaceReveal(
        place_id=place.id, name=place.name, summary=place.summary, type=place.type, city=place.city,
        country=place.country, location=GameLocation(lat=place.lat, lng=place.lng),
        photo_credit=place.photo_credit, photo_credit_url=place.photo_credit_url)


def _round_place(db: FirestoreClient, uid: str, round_id: str, transaction: Optional[firestore.Transaction] = None
                 ) -> tuple[dict, GamePlace]:
    snap = repo.round_ref(db, uid, round_id).get(transaction=transaction)
    if not snap.exists:
        raise GameRoundNotFound()  # rounds live under the player, so another player's id is simply not there
    doc = snap.to_dict() or {}
    place = repo.get_place(db, str(doc.get("placeId") or ""))
    if place is None:
        raise GameRoundNotFound()  # its place was taken out of the pool
    return doc, place


@firestore.transactional
def _record_guess(transaction: firestore.Transaction, db: FirestoreClient, uid: str, round_id: str,
                  guess: GuessIn) -> GuessResult:
    doc, place = _round_place(db, uid, round_id, transaction)
    if doc.get("guessedAt") is not None:
        raise GameRoundAlreadyGuessed()
    result = score_guess(place, guess)
    transaction.update(repo.round_ref(db, uid, round_id), {
        "guessedAt": repo.now(),
        "guess": guess.model_dump(mode="json"),
        "result": result.model_dump(mode="json", exclude={"place"}),
    })
    return result


def make_guess(db: FirestoreClient, uid: str, round_id: str, guess: GuessIn) -> GuessResult:
    """Score the round's one guess and reveal its place. A second guess on the same round is refused."""
    return _record_guess(db.transaction(max_attempts=5), db, uid, round_id, guess)


def tally(taste: Taste, place: GamePlace, verdict: Optional[str], step: int) -> Taste:
    """The taste with this place's verdict ("keep" | "toss") counted (step 1) or taken back (step -1)."""
    if verdict not in ("keep", "toss"):
        return taste
    out: Taste = {dim: {k: dict(v) for k, v in (taste.get(dim) or {}).items()} for dim in ("country", "category")}
    for dim, key in (("country", place.country), ("category", place.category)):
        if not key:
            continue
        counts = out[dim].setdefault(key, {"keep": 0, "toss": 0})
        counts[verdict] = max(0, int(counts.get(verdict) or 0) + step)
    return out


@firestore.transactional
def _record_verdict(transaction: firestore.Transaction, db: FirestoreClient, uid: str, round_id: str,
                    keep: bool) -> VerdictOut:
    doc, place = _round_place(db, uid, round_id, transaction)
    if doc.get("guessedAt") is None:
        raise GameRoundNotGuessed()  # keeping before the reveal would tell the player nothing, and the pool a lot
    state_ref = repo.progress_ref(db, uid)
    state = state_ref.get(transaction=transaction)
    progress = repo.to_progress(state.to_dict() if state.exists else None)
    before, after = doc.get("verdict"), "keep" if keep else "toss"
    kept = [k for k in progress.kept if k != place.id] + ([place.id] if keep else [])
    kept = kept[-repo.KEPT_CAP:]
    if before != after:
        taste = tally(tally(progress.taste, place, before, -1), place, after, 1)
        transaction.update(repo.round_ref(db, uid, round_id), {"verdict": after, "verdictAt": repo.now()})
        transaction.set(state_ref, {"seen": progress.seen, "kept": kept, "taste": taste})
    elif kept != progress.kept:  # kept again after being taken out of the suitcase: the taste already counts it
        transaction.set(state_ref, {"kept": kept}, merge=True)
    return VerdictOut(kept=keep, suitcase_size=len(kept))


def set_verdict(db: FirestoreClient, uid: str, round_id: str, keep: bool) -> VerdictOut:
    """Keep the round's place (into the suitcase) or toss it, once it's been guessed. Changing a verdict moves its
    count; giving the same one again changes nothing."""
    return _record_verdict(db.transaction(max_attempts=5), db, uid, round_id, keep)


def remove_from_suitcase(db: FirestoreClient, uid: str, place_id: str) -> None:
    """Take a place out of the suitcase (no error if it isn't there). The taste keeps the keep: the player still
    liked it in play, they just don't want it on this trip."""
    repo.progress_ref(db, uid).set({"kept": firestore.ArrayRemove([place_id])}, merge=True)


def empty_suitcase(db: FirestoreClient, uid: str) -> None:
    """Take every place out of the suitcase. As with one, the taste keeps the keeps."""
    repo.progress_ref(db, uid).set({"kept": []}, merge=True)


def suitcase(db: FirestoreClient, uid: str) -> SuitcaseOut:
    kept = repo.get_places(db, repo.load_progress(db, uid).kept)
    return SuitcaseOut(places=[reveal(p) for p in reversed(kept)])


def round_photo_url(db: FirestoreClient, uid: str, round_id: str) -> str:
    _, place = _round_place(db, uid, round_id)
    host = (urlsplit(place.photo_url).hostname or "").lower()
    if urlsplit(place.photo_url).scheme != "https" or not (
            host in PHOTO_HOSTS or host.endswith(PHOTO_HOST_SUFFIXES)):
        raise GamePhotoUnavailable()
    return place.photo_url


async def fetch_photo(url: str) -> tuple[bytes, str]:
    """The photo's bytes and content type, fetched for the player so its address stays on the server."""
    try:
        res = await shared_http().get(url, headers={"User-Agent": get_recommender_settings().wikimedia_user_agent})
    except httpx.HTTPError as exc:
        raise GamePhotoUnavailable() from exc
    content_type = res.headers.get("content-type", "").split(";")[0].strip()
    if res.status_code != 200 or not content_type.startswith("image/") or len(res.content) > MAX_PHOTO_BYTES:
        raise GamePhotoUnavailable()
    return res.content, content_type
