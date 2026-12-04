"""Browse Trips, a page at a time (GET /trips/browse/page and /trips/browse/suggested): the page asks for 12 trips
and gets 12, and more only when the traveler presses View more, searches, or filters, never the whole list.

Listed trips are read newest first in batches (FETCH_BATCH), each batch checked against the section (curated or
community), the search and the filters, until a page is full; the cursor is when the last trip looked at was updated,
so the next page carries on from there. Suggestions rank every listed trip for the traveler (up to SUGGEST_SCAN of the
newest), so they're ranked here, from a listing shared by everyone (listing), and kept per traveler
(services/suggestions.py).

Regions and the search match the way the homepage's shelf still reads its 12 trips in the browser
(frontend/src/lib/browseFilters.ts); suggestions are only worked out here.
"""

from __future__ import annotations

import logging
import math
import re
import statistics
import threading
import time
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.repositories import trips as trips_repo
from app.schemas.trips import BrowseTripOut, TripOut
from app.schemas.users import UserOut

logger = logging.getLogger(__name__)

PAGE_SIZE = 12
FETCH_BATCH = 40
# At most this many trips are looked at for one page (a search that matches almost nothing stops here, and says so
# with a cursor to carry on from).
MAX_SCAN = 400
SUGGEST_SCAN = 300
STARTER_COUNT = 6
STARTER_REASON = "Picked by the Waypoint team to get you started"
CURATED_USERNAME = "waypoint_originals"

# "collection": what Browse Trips' collections are made of: every curated trip, and travelers' trips rated
# COLLECTION_MIN_RATING or higher.
Section = Literal["curated", "community", "all", "collection"]
COLLECTION_MIN_RATING = 4.6
Region = Literal["north-america", "latin-america", "europe", "asia", "africa-middle-east", "oceania"]
Budget = Literal["budget", "moderate", "premium"]


# --- Regions, from where a trip says it goes (as lib/browseFilters.ts) ---

_COUNTRIES: dict[str, str] = {
    **dict.fromkeys(["united states", "united states of america", "usa", "canada", "mexico"], "north-america"),
    **dict.fromkeys([
        "guatemala", "belize", "costa rica", "panama", "el salvador", "honduras", "nicaragua", "cuba",
        "dominican republic", "jamaica", "puerto rico", "bahamas", "brazil", "argentina", "chile", "peru", "colombia",
        "ecuador", "bolivia", "uruguay", "paraguay", "venezuela"], "latin-america"),
    **dict.fromkeys([
        "united kingdom", "uk", "england", "scotland", "wales", "ireland", "france", "germany", "italy", "spain",
        "portugal", "netherlands", "belgium", "luxembourg", "switzerland", "austria", "greece", "croatia", "slovenia",
        "hungary", "poland", "czechia", "czech republic", "slovakia", "denmark", "norway", "sweden", "finland",
        "iceland", "estonia", "latvia", "lithuania", "romania", "bulgaria", "serbia", "montenegro", "albania", "malta",
        "cyprus", "monaco", "andorra"], "europe"),
    **dict.fromkeys([
        "japan", "china", "south korea", "korea", "taiwan", "hong kong", "thailand", "vietnam", "viet nam", "cambodia",
        "laos", "malaysia", "singapore", "indonesia", "philippines", "india", "nepal", "sri lanka", "maldives",
        "mongolia"], "asia"),
    **dict.fromkeys([
        "turkey", "türkiye", "united arab emirates", "israel", "jordan", "qatar", "saudi arabia", "oman", "egypt",
        "morocco", "tunisia", "south africa", "kenya", "tanzania", "namibia", "botswana", "ghana", "nigeria"],
        "africa-middle-east"),
    **dict.fromkeys(["australia", "new zealand", "fiji"], "oceania"),
}
_US_AND_CANADA_CODES = frozenset((
    "al ak az ar ca co ct de fl ga id il in ia ks ky la me md ma mi mn ms mo mt ne nv nh nj nm ny nc nd oh ok or pa ri "
    "sc sd tn tx ut vt va wa wv wi wy dc on qc bc ab mb sk ns nb nl pe").split())
_FROM_LAND_MASS = {"north_america": "north-america", "hawaii": "north-america", "puerto_rico": "latin-america",
                   "japan": "asia", "oceania": "oceania", "iceland": "europe"}


def _place_region(place: str) -> Optional[str]:
    from app.services.trips import _region_bucket

    parts = [p.strip() for p in place.lower().split(",") if p.strip()]
    for part in reversed(parts):
        if part in _COUNTRIES:
            return _COUNTRIES[part]
    if any(part in _US_AND_CANADA_CODES for part in parts[1:]):
        return "north-america"
    bucket = _region_bucket(place)
    return _FROM_LAND_MASS.get(bucket) if bucket else None


def trip_regions(summary: str) -> set[str]:
    """Every region a trip goes through: a road trip's summary names each end ("Paris, France → Berlin, Germany")."""
    return {r for place in re.split(r"→|->", summary) if (r := _place_region(place))}


# --- Matching ---

MAX_TRIP_DAYS = 30  # the longest trip the trip form allows


@dataclass
class Filters:
    q: str = ""
    region: Optional[str] = None
    styles: list[str] = field(default_factory=list)
    budget: Optional[str] = None
    # Trip length, days, both ends included: None for no limit on that side.
    min_days: Optional[int] = None
    max_days: Optional[int] = None
    # "road_trip" or "destination": only that kind of trip (Browse Trips' collections, e.g. Road trips).
    trip_type: Optional[str] = None


def trip_days(trip: BrowseTripOut) -> int:
    return (trip.end_date - trip.start_date).days + 1


def is_curated(trip: BrowseTripOut) -> bool:
    return (trip.owner_username or "").lower() == CURATED_USERNAME


def in_collections(trip: BrowseTripOut) -> bool:
    """Whether a trip can be in Browse Trips' collections: a curated one always; a traveler's once it's rated
    COLLECTION_MIN_RATING or higher."""
    return is_curated(trip) or (trip.rating_average or 0) >= COLLECTION_MIN_RATING


def _matches_search(trip: BrowseTripOut, q: str) -> bool:
    words = q.lower().split()
    if not words:
        return True
    haystack = " ".join([
        trip.name, trip.destination_summary, f"@{trip.owner_username}" if trip.owner_username else "", trip.pace,
        *trip.styles, "road trip" if trip.trip_type == "road_trip" else "destination",
    ]).lower()
    return all(word in haystack for word in words)


def matches(trip: BrowseTripOut, section: Section, filters: Filters) -> bool:
    if section == "curated" and not is_curated(trip):
        return False
    if section == "community" and is_curated(trip):
        return False
    if section == "collection" and not in_collections(trip):
        return False
    if not _matches_search(trip, filters.q):
        return False
    if filters.region and filters.region not in trip_regions(trip.destination_summary):
        return False
    if filters.styles and not set(trip.styles) & set(filters.styles):
        return False
    if filters.budget and trip.budget_band != filters.budget:
        return False
    if filters.min_days is not None and trip_days(trip) < filters.min_days:
        return False
    if filters.max_days is not None and trip_days(trip) > filters.max_days:
        return False
    if filters.trip_type and trip.trip_type != filters.trip_type:
        return False
    return True


# --- Pages ---

@dataclass
class Page:
    items: list[BrowseTripOut]
    next_cursor: Optional[str]


def _listed(trips: list[TripOut]) -> list[BrowseTripOut]:
    from app.services.trips import browse_out

    return [browse_out(t) for t in trips]


def browse_page(db: FirestoreClient, section: Section, filters: Filters, cursor: Optional[str],
                limit: int = PAGE_SIZE) -> Page:
    """The next `limit` listed trips that match, newest first, from `cursor` (an ISO time: from where the last page
    stopped). next_cursor is None when there are no more."""
    after = datetime.fromisoformat(cursor) if cursor else None
    found: list[BrowseTripOut] = []
    scanned = 0
    while scanned < MAX_SCAN:
        batch = trips_repo.list_browse_trips_after(db, after, FETCH_BATCH)
        if not batch:
            return Page(found, None)
        for trip, listed in zip(batch, _listed(batch)):
            scanned += 1
            after = trip.updated_at
            # Published as a separate copy (services/trip_publishing.py): the copy is listed in its place.
            if not trip.published_as and matches(listed, section, filters):
                found.append(listed)
                if len(found) == limit:
                    return Page(found, after.isoformat())
        if len(batch) < FETCH_BATCH:
            return Page(found, None)
    return Page(found, after.isoformat() if after else None)


# --- Suggested for You ---

PROFILE_STYLE_WEIGHT = 2.0
TRIP_STYLE_WEIGHT = 1.0
MAX_TRIP_STYLE_WEIGHT = 3.0
PACE_BONUS = 0.75
TRIP_TYPE_BONUS = 1.0
EXCLUDED_STYLE_PENALTY = 3.0
# Spending: a trip costing a day what the traveler's own trips do gets up to COST_BONUS, less the further it is, and
# nothing at COST_RANGE times as much (or a COST_RANGE-th as much) or beyond. Similar enough to say so in its reason
# from SIMILAR_COST on (within about 1.5 times).
COST_BONUS = 1.0
COST_RANGE = 3.0
SIMILAR_COST = 0.6


@dataclass
class Taste:
    styles: dict[str, float]
    excluded_styles: set[str]
    excluded_places: list[str]
    pace: Optional[str]
    trip_types: dict[str, float]
    own_trip_ids: set[str]
    # What their own trips cost a day, all in (the middle one), from their plans' totals, else their budgets: None
    # with neither (then cost plays no part).
    daily_cost: Optional[float] = None

    def has_any(self) -> bool:
        return bool(self.styles) or bool(self.trip_types)


def taste_of(caller: UserOut, own_trips: list[TripOut]) -> Taste:
    prefs = caller.preferences
    styles: dict[str, float] = {s: PROFILE_STYLE_WEIGHT for s in (prefs.styles if prefs else [])}
    from_trips: Counter[str] = Counter()
    for trip in own_trips:
        for style in set(trip.preferences.trip_styles or []) | set(trip.preferences.styles or []):
            from_trips[style] += TRIP_STYLE_WEIGHT
    for style, weight in from_trips.items():
        styles[style] = styles.get(style, 0.0) + min(weight, MAX_TRIP_STYLE_WEIGHT)
    excluded_styles = set(prefs.excluded_styles if prefs else [])
    for style in excluded_styles:
        styles.pop(style, None)
    excluded_places = [(p.name or p.description or "").strip().lower() for p in (prefs.excluded_locations if prefs else [])]
    pace = prefs.pacing if prefs else None
    if not pace and own_trips:
        paces = Counter(t.preferences.pace for t in own_trips if t.preferences.pace)
        pace = paces.most_common(1)[0][0] if paces else None
    types: Counter[str] = Counter(t.trip_type for t in own_trips)
    trip_types = {k: v / len(own_trips) for k, v in types.items()} if own_trips else {}
    return Taste(styles, excluded_styles, [p for p in excluded_places if p], pace, trip_types,
                 {t.id for t in own_trips}, usual_daily_cost(own_trips))


def _per_day(total: Optional[float], days: int) -> Optional[float]:
    return float(total) / max(1, days) if total is not None and total > 0 else None


def _trip_daily_cost(trip: TripOut) -> Optional[float]:
    """What a trip costs one traveler a day, all in: its plan's total (costUsd: visits, meals, getting around,
    flights and places to stay) over its days, else its budget over them (a plan made before costs were kept, or
    none yet: the budget is what they meant to spend, all in too)."""
    days = (trip.end_date - trip.start_date).days + 1
    return _per_day(trip.cost_usd, days) or _per_day(trip.preferences.budget, days)


def listed_daily_cost(trip: BrowseTripOut) -> Optional[float]:
    """What a listed trip costs one traveler a day, all in: its card's price over its days."""
    return _per_day(trip.cost_usd, trip_days(trip))


def usual_daily_cost(own_trips: list[TripOut]) -> Optional[float]:
    """What the traveler's own trips spend a day: the middle of them (one lavish trip doesn't move it)."""
    costs = sorted(c for c in (_trip_daily_cost(t) for t in own_trips) if c is not None)
    return statistics.median(costs) if costs else None


def cost_closeness(trip_cost: Optional[float], usual: Optional[float]) -> float:
    """How near a trip's daily cost is to the traveler's usual, 1 (the same) to 0 (COST_RANGE times apart or more,
    either way: half as much is as far as twice as much). 0 when either isn't known."""
    if not trip_cost or not usual or trip_cost <= 0 or usual <= 0:
        return 0.0
    return max(0.0, 1.0 - abs(math.log(trip_cost / usual)) / math.log(COST_RANGE))


def _goes_somewhere_excluded(trip: BrowseTripOut, places: list[str]) -> bool:
    where = f"{trip.destination_summary} {trip.name}".lower()
    for place in places:
        name = place.split(",")[0].strip()
        if name and re.search(rf"\b{re.escape(name)}\b", where):
            return True
    return False


def _join(words: list[str]) -> str:
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


# A style as it reads in "Because you like ...".
_STYLE_WORDS = {
    "roadside": "roadside stops",
    "cities": "city breaks",
    "family": "family trips",
    "parks": "parks",
    "entertainment": "entertainment",
    "relaxation": "relaxing trips",
    "adventure": "adventure",
    "museums": "museums",
}


def _style_words(style: str) -> str:
    return _STYLE_WORDS.get(style, style.replace("_", " "))


def reason_for(top_styles: list[str], trip_type: Optional[str], pace: Optional[str],
               similar_cost: bool = False) -> str:
    """Why a trip is suggested, about the traveler: "Because you like food and museums, often plan road trips and
    travel at a relaxed pace". trip_type and pace only when the trip shares them (the kind they plan most, their
    pace); similar_cost when it spends a day about what their trips do."""
    clauses = [f"like {_join([_style_words(s) for s in top_styles])}"]
    if trip_type:
        clauses.append("often plan road trips" if trip_type == "road_trip" else "often plan trips to one destination")
    if pace:
        clauses.append(f"travel at a {pace} pace")
    if similar_cost:
        clauses.append("spend about this much a day on your trips")
    return f"Because you {_join(clauses)}"


def suggest(trips: list[BrowseTripOut], taste: Taste) -> list[tuple[BrowseTripOut, str]]:
    """The listed trips worth this traveler's look, best first, with why. Leaves out their own trips, trips to places
    they excluded or built around a style they excluded, and trips that share no style they like. A style counts
    PROFILE_STYLE_WEIGHT from the profile, plus TRIP_STYLE_WEIGHT for each of their trips using it (capped). On top:
    the same pace, the kind of trip they plan most (destination or road trip), and spending a day about what their
    own trips do, all in (COST_BONUS, less the further from it): flights and places to stay are part of what a trip
    costs, so they count there.

    Never counted: hotel and flight choices (kinds of places to stay, airlines, whether either is suggested), in the
    profile or on a trip. Copying a trip, a traveler picks their own flights and hotels, so those choices say
    nothing about whether a trip suits them."""
    ranked: list[tuple[float, float, BrowseTripOut, str]] = []
    for trip in trips:
        if trip.id in taste.own_trip_ids or _goes_somewhere_excluded(trip, taste.excluded_places):
            continue
        matched = [s for s in trip.styles if s in taste.styles]
        if not matched or (trip.styles and trip.styles[0] in taste.excluded_styles):
            continue
        score = sum(taste.styles[s] for s in matched)
        score -= EXCLUDED_STYLE_PENALTY * sum(1 for s in trip.styles if s in taste.excluded_styles)
        same_pace = taste.pace is not None and trip.pace == taste.pace
        score += PACE_BONUS if same_pace else 0
        share = taste.trip_types.get(trip.trip_type, 0.0)
        score += share * TRIP_TYPE_BONUS
        closeness = cost_closeness(listed_daily_cost(trip), taste.daily_cost)
        score += closeness * COST_BONUS
        if score <= 0:
            continue
        top = sorted(matched, key=lambda s: -taste.styles[s])[:2]
        reason = reason_for(top, trip.trip_type if share >= 0.5 else None, trip.pace if same_pace else None,
                            similar_cost=closeness >= SIMILAR_COST)
        ranked.append((score, trip.updated_at.timestamp(), trip, reason))
    ranked.sort(key=lambda r: (-r[0], -r[1]))
    return [(trip, reason) for _, _, trip, reason in ranked]


def _shared_reason(trip: BrowseTripOut) -> str:
    if is_curated(trip):
        return STARTER_REASON
    return f"Recently shared by @{trip.owner_username}" if trip.owner_username else "Recently shared by a traveler"


def starters(
    trips: list[BrowseTripOut], taste: Optional[Taste], count: int = STARTER_COUNT, exclude: frozenset[str] = frozenset(),
) -> list[tuple[BrowseTripOut, str]]:
    """Trips to show when there's nothing (or not enough) to suggest from the traveler's tastes: the Waypoint team's
    first, then the newest community trips, each newest first. Still leaves out their own trips, places they excluded,
    trips built around a style they excluded, and any in `exclude` (picks already made)."""
    allowed = [
        t for t in trips if t.id not in exclude and (taste is None or (
            t.id not in taste.own_trip_ids and not _goes_somewhere_excluded(t, taste.excluded_places)
            and not (t.styles and t.styles[0] in taste.excluded_styles)))
    ]
    allowed.sort(key=lambda t: (not is_curated(t), -t.updated_at.timestamp()))
    return [(t, _shared_reason(t)) for t in allowed[:count]]


Why = Literal["signed_out", "no_taste", "no_match"]


@dataclass
class SuggestedPage:
    items: list[tuple[BrowseTripOut, str]]
    next_offset: Optional[int]
    # Why there are no picks of the traveler's own (and these are curated stand-ins); None when there are.
    why: Optional[Why]


# --- The listing, shared ---

LISTING_TTL_S = 300.0
@dataclass(frozen=True)
class Listed:
    """A listed trip as strangers see it, with its budget (private: only sorted by, never sent)."""

    out: BrowseTripOut
    budget: Optional[float]


_listing: Optional[tuple[float, list[Listed]]] = None


_listing_lock = threading.Lock()


def _listed_with_budget(db: FirestoreClient) -> list[Listed]:
    """The shared listing, read again once it's LISTING_TTL_S old. One read at a time: requests that find it stale
    together (the Collections tab asks for its eight rows at once) wait for that read rather than each making their
    own, which would cost SUGGEST_SCAN documents apiece."""
    global _listing
    current = _listing
    if current is not None and time.monotonic() - current[0] <= LISTING_TTL_S:
        return current[1]
    with _listing_lock:
        current = _listing  # read while this one waited for the lock: use it
        if current is None or time.monotonic() - current[0] > LISTING_TTL_S:
            current = (time.monotonic(), _read_listing(db))
            _listing = current
        return current[1]


def _read_listing(db: FirestoreClient) -> list[Listed]:
    """Every listed trip, newest first: from the browse index (services/browse_index.py: a few documents), or, until
    it's been built, the SUGGEST_SCAN newest listed trips themselves."""
    from app.services import browse_index

    entries = None
    try:
        entries = browse_index.read_entries(db)
    except Exception as exc:  # the trips themselves, then
        logger.warning("Couldn't read the browse index: %r", exc)
    if entries is None:
        trips = [t for t in trips_repo.list_browse_trips_after(db, None, SUGGEST_SCAN) if not t.published_as]
        return [Listed(out, t.preferences.budget) for t, out in zip(trips, _listed(trips))]
    from app.services.trips import listed_budget_band

    listed: list[Listed] = []
    for entry in entries:
        try:
            out = BrowseTripOut.model_validate(entry)
            # Entries saved before the band followed the card's price: put each in the band its price shows.
            band = listed_budget_band(out.cost_usd, entry.get("budget"), out.start_date, out.end_date)
            if band is not None and band != out.budget_band:
                out = out.model_copy(update={"budget_band": band})
            listed.append(Listed(out, entry.get("budget")))
        except Exception as exc:  # one card that can't be read doesn't hide the rest
            logger.warning("Skipping a browse index entry: %r", exc)
    listed.sort(key=lambda t: t.out.updated_at, reverse=True)
    return listed


def cached_ids() -> Optional[set[str]]:
    """The listed trips' ids as this process last read them, without reading anything; None when it hasn't yet."""
    current = _listing
    return {t.out.id for t in current[1]} if current is not None else None


def listing(db: FirestoreClient) -> list[BrowseTripOut]:
    """The newest SUGGEST_SCAN listed trips, kept in memory for LISTING_TTL_S and shared by every traveler: rebuilding
    someone's suggestions, the signed-out stand-ins and sorted Browse Trips pages read from it instead of from
    Firestore each time."""
    return [t.out for t in _listed_with_budget(db)]


# --- Sorted pages ---

Sort = Literal["rating_desc", "rating_asc", "price_asc", "price_desc", "length_asc", "length_desc", "newest", "oldest"]


def _sort_key(sort: Sort):  # type: ignore[no-untyped-def]
    """How to order listed trips for `sort`. What a sort can't place (no rating, no budget) goes last either way; ties
    go to more ratings, then the newest."""
    newest = lambda t: -t.out.updated_at.timestamp()
    if sort in ("rating_desc", "rating_asc"):
        sign = -1 if sort == "rating_desc" else 1
        return lambda t: (t.out.rating_average is None, sign * (t.out.rating_average or 0), -t.out.rating_count,
                          newest(t))
    if sort in ("price_asc", "price_desc"):
        # What it actually costs (its card's price), else the budget its owner set until the price is known.
        sign = 1 if sort == "price_asc" else -1
        price = lambda t: t.out.cost_usd if t.out.cost_usd is not None else t.budget
        return lambda t: (not price(t), sign * (price(t) or 0), newest(t))
    if sort in ("length_asc", "length_desc"):
        sign = 1 if sort == "length_asc" else -1
        return lambda t: (sign * trip_days(t.out), newest(t))
    if sort == "oldest":
        return lambda t: t.out.updated_at.timestamp()
    return newest


def sorted_page(db: FirestoreClient, section: Section, filters: Filters, sort: Sort, cursor: Optional[str],
                limit: int = PAGE_SIZE) -> Page:
    """A page of the section's matching trips in `sort`'s order, from the shared listing (the SUGGEST_SCAN newest,
    kept LISTING_TTL_S). `cursor`: how many came before (the page before's next_cursor)."""
    start = int(cursor) if cursor and cursor.isdigit() else 0
    matching = sorted((t for t in _listed_with_budget(db) if matches(t.out, section, filters)), key=_sort_key(sort))
    page = [t.out for t in matching[start:start + limit]]
    end = start + len(page)
    return Page(page, str(end) if end < len(matching) else None)


def clear_listing() -> None:
    """Forget the shared listing (tests; a trip just listed or unlisted shows within LISTING_TTL_S anyway)."""
    global _listing
    _listing = None


# --- Collections: Browse Trips' trips grouped by theme ---
# The same themes as the page's (frontend/src/lib/browseCollections.ts), by id: each a set of filters over the
# collection section (every curated trip, and travelers' rated COLLECTION_MIN_RATING or higher), the highest rated
# first. A collection no trip fits yet is simply left out of the tab until one does.

COLLECTIONS: dict[str, Filters] = {
    "weekend": Filters(max_days=3),
    "week": Filters(min_days=5, max_days=9),
    "long": Filters(min_days=10),
    "road": Filters(trip_type="road_trip"),
    "scenic": Filters(trip_type="road_trip", styles=["roadside", "nature"]),
    "city": Filters(trip_type="destination", styles=["cities"]),
    "food": Filters(styles=["food"]),
    "outdoors": Filters(styles=["nature", "parks"]),
    "beaches": Filters(styles=["beaches"]),
    "adventure": Filters(styles=["adventure"]),
    "culture": Filters(styles=["museums", "sightseeing"]),
    "history": Filters(styles=["history", "landmarks"]),
    "art": Filters(styles=["art"]),
    "nightlife": Filters(styles=["nightlife", "entertainment"]),
    "family": Filters(styles=["family"]),
    "relax": Filters(styles=["relaxation"]),
    "shopping": Filters(styles=["shopping"]),
    "budget": Filters(budget="budget"),
    "premium": Filters(budget="premium"),
    "north-america": Filters(region="north-america"),
    "europe": Filters(region="europe"),
    "asia": Filters(region="asia"),
    "latin-america": Filters(region="latin-america"),
    "africa-middle-east": Filters(region="africa-middle-east"),
    "oceania": Filters(region="oceania"),
}


@dataclass
class CollectionRow:
    id: str
    items: list[BrowseTripOut]
    more: bool


def collections(db: FirestoreClient, q: str = "", per_row: int = PAGE_SIZE) -> list[CollectionRow]:
    """Every collection's first `per_row` trips (that match the search), in one go from the shared listing: one
    request for the whole Collections tab. Empty ones are left out."""
    rows: list[CollectionRow] = []
    for collection_id, base in COLLECTIONS.items():
        filters = Filters(**{**base.__dict__, "q": q})
        page = sorted_page(db, "collection", filters, "rating_desc", None, per_row)
        if page.items:
            rows.append(CollectionRow(collection_id, page.items, page.next_cursor is not None))
    return rows
