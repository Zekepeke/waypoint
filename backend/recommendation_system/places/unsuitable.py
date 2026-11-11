"""Places never planned or shown: ones that no longer exist (closed, gone) and ones on the blocklist (hate groups).

The checks, by when what they need is known:

- While searching (every candidate, `Candidates.add`): the name says it's closed ("Cascabel (closed)"), OpenStreetMap
  marks it gone (a disused:/abandoned:/was:/demolished: tag, an end_date past), its Wikidata id is one already found
  gone (below), or its name or short description is on the blocklist.
- When a plan's places get their Wikipedia text (places/details.py, after planning): the article's opening sentence
  says it's gone ("Euclid Beach Park was an amusement park...", "...has since closed"). Its Wikidata id is then
  remembered (KnownGone), so later plans never pick it, and the plan it was found in leaves it out.
- On every read of a stored plan (drop_from_plan): all of the above, so trips planned before a rule existed lose
  those places too, without being planned again.

The blocklist matches a place's name and its short "what it is" description only, never its article text: a civil
rights museum's or a church's history can name the Klan, and that's no reason to leave it out.
Phrases are in config (sources.place_gone_*, sources.blocked_place_*), so the lists can grow without code.
"""

from __future__ import annotations

import logging
import re
import threading
import time
from datetime import date
from typing import Any, Iterable, Optional

from recommendation_system.config import RecommenderConfig

logger = logging.getLogger(__name__)

# OpenStreetMap's lifecycle prefixes: "disused:amenity=restaurant" is a restaurant that isn't one any more.
_LIFECYCLE = re.compile(r"^(disused|abandoned|was|demolished|razed|removed|destroyed|dismantled):")
_YEAR = re.compile(r"(\d{4})")


def _has_phrase(text: str, phrase: str) -> bool:
    return re.search(rf"(?<![\w]){re.escape(phrase)}(?![\w])", text) is not None


def _first_sentence(text: str) -> str:
    # Stops at the first full stop that ends a sentence (not "St." or "U.S."): good enough for an opening line.
    match = re.search(r"(?<!\b[A-Z])(?<!\bSt)(?<!\bMt)\.\s", text)
    return text[: match.start()] if match else text


def name_says_closed(name: str, config: RecommenderConfig) -> bool:
    """'Henry Wahner's (Closed)', 'Joe's Diner - permanently closed', 'Cafe X [defunct]'."""
    lower = name.lower().strip()
    for word in config.sources.place_gone_name_words:
        if re.search(rf"[(\[]\s*(permanently\s+)?{re.escape(word)}\s*[)\]]", lower):
            return True
        if re.search(rf"[-–—:|]\s*(permanently\s+)?{re.escape(word)}\s*$", lower):
            return True
    return False


def osm_says_gone(raw: dict[str, Any], today: Optional[date] = None) -> bool:
    """A lifecycle tag (disused:shop=..., was:amenity=...) or an end_date in the past."""
    if any(_LIFECYCLE.match(str(key)) for key in raw):
        return True
    end = raw.get("end_date")
    if isinstance(end, str) and (year := _YEAR.search(end)):
        return int(year.group(1)) < (today or date.today()).year
    return False


def article_says_gone(about: Optional[str], config: RecommenderConfig) -> bool:
    """The opening of a Wikipedia article says the place is gone: "X was a museum/restaurant/amusement park..." in
    its first sentence (not an ancient or ruined one: its remains are the sight), or a closure ("has since closed",
    "ceased operations") anywhere in the extract. "Closed in 2016" alone doesn't count: plenty of places closed in a
    year and opened again."""
    if not about:
        return False
    text = about.lower()
    if any(_has_phrase(text, phrase) for phrase in config.sources.place_gone_phrases):
        return True
    first = _first_sentence(text)
    # An ancient theatre or a ruined abbey "was" one, and what's left of it is the sight (the Theatre of Marcellus).
    if re.search(r"\b(ancient|roman|greek|medieval|ruin(s|ed)?|prehistoric|archaeological)\b", first):
        return False
    kinds = "|".join(re.escape(k) for k in config.sources.place_gone_kinds)
    # "Was a restaurant", not "was the first gallery" (a claim about a place still there: the Manly Art Gallery).
    return re.search(rf"\b(was|were) an? (?:[\w'’-]+ ){{0,3}}(?:{kinds})\b", first) is not None


def blocked(name: str, description: Optional[str], wikidata: Optional[str], config: RecommenderConfig) -> bool:
    """On the blocklist (sources.blocked_place_*): its name or short description names a hate group, or its
    Wikidata id is listed."""
    if wikidata and wikidata in set(config.sources.blocked_place_wikidata):
        return True
    text = f"{name} | {description or ''}".lower()
    return any(_has_phrase(text, phrase) for phrase in config.sources.blocked_place_phrases)


class KnownGone:
    """Wikidata ids of places found gone from their article text, shared by every plan: kept in memory, stored in
    Firestore (knowledge/places: goneWikidata) so other processes and later runs know them too. Read again every
    REFRESH_S. Best effort: a failed read or write only means a gone place may be picked once more, then dropped."""

    COLLECTION = "knowledge"
    DOCUMENT = "places"
    FIELD = "goneWikidata"
    REFRESH_S = 600.0

    def __init__(self) -> None:
        self._ids: set[str] = set()
        self._read_at = 0.0
        self._lock = threading.Lock()

    def __contains__(self, qid: object) -> bool:
        with self._lock:
            return qid in self._ids

    def refresh(self, db: Any) -> None:
        if db is None or time.monotonic() - self._read_at < self.REFRESH_S:
            return
        try:
            snap = db.collection(self.COLLECTION).document(self.DOCUMENT).get()
            stored = (snap.to_dict() or {}).get(self.FIELD) if snap.exists else None
            with self._lock:
                self._ids |= {q for q in stored or [] if isinstance(q, str)}
                self._read_at = time.monotonic()
        except Exception as exc:
            logger.warning("Couldn't read the places known gone: %r", exc)

    def add(self, db: Any, qids: Iterable[str]) -> None:
        new = {q for q in qids if q}
        with self._lock:
            new -= self._ids
            self._ids |= new
        if not new or db is None:
            return
        try:
            from google.cloud import firestore

            db.collection(self.COLLECTION).document(self.DOCUMENT).set(
                {self.FIELD: firestore.ArrayUnion(sorted(new))}, merge=True)
            logger.info("Places found gone: %s", ", ".join(sorted(new)))
        except Exception as exc:
            logger.warning("Couldn't store places found gone %s: %r", sorted(new), exc)

    def clear(self) -> None:  # tests
        with self._lock:
            self._ids.clear()
            self._read_at = 0.0


known_gone = KnownGone()


def unsuitable_candidate(name: str, summary: Optional[str], wikidata: Optional[str], config: RecommenderConfig) -> bool:
    """Whether a place found while searching is never to be planned (the checks that need no article text)."""
    return (name_says_closed(name, config) or (wikidata is not None and wikidata in known_gone)
            or blocked(name, summary, wikidata, config))


def _qid(place_id: Optional[str], wikidata: Optional[str]) -> Optional[str]:
    if wikidata:
        return wikidata
    return place_id if place_id and re.fullmatch(r"Q\d+", place_id) else None


def drop_from_plan(days: list[Any], recommendations: list[Any], config: RecommenderConfig, db: Any = None) -> list[str]:
    """Leave out of a plan (its days' activities and its places, in place) every place that's gone or blocked, by
    everything now known about it, and remember the ones its article showed gone. Returns the names left out."""
    gone_now: set[str] = set()
    dropped: list[str] = []

    def unsuitable(name: str, summary: Optional[str], about: Optional[str], place_id: Optional[str],
                   wikidata: Optional[str]) -> bool:
        qid = _qid(place_id, wikidata)
        if article_says_gone(about, config):
            if qid:
                gone_now.add(qid)
            return True
        return unsuitable_candidate(name, summary, qid, config)

    wikidata_of = {r.place_id: getattr(r, "wikidata", None) for r in recommendations}
    for day in days:
        kept = []
        for act in day.activities:
            if act.place_id and not getattr(act, "must_visit", False) and unsuitable(
                    act.name, act.summary, act.about, act.place_id, wikidata_of.get(act.place_id)):
                dropped.append(act.name)
                continue
            kept.append(act)
        day.activities = kept
    keep = [r for r in recommendations if r.status == "skipped" or not unsuitable(
        r.name, r.summary, r.about, r.place_id, getattr(r, "wikidata", None))]
    dropped += [r.name for r in recommendations if r not in keep and r.name not in dropped]
    recommendations[:] = keep
    if gone_now:
        known_gone.add(db, gone_now)
    return dropped
