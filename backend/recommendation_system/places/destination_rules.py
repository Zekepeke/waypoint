"""Which places are worth a trip of their own, and how much: the rules the stored destination list is built by.

The scan (places/destination_scan.py) finds every settlement covered by enough Wikipedia editions, and the parks,
World Heritage Sites, famous attractions and ski areas, with what Wikidata and English Wikivoyage say about each.
`rate` keeps the ones worth a trip and scores them (config `destinations`):

- Cities by size: major (a million people and up, globally recognized), medium (350k) and small (100k), the medium
  and small ones only with something to go for (a score of medium_min_score / small_min_score).
- Smaller places only when known for tourism: a resort town, a World Heritage Site in town, a substantial Wikivoyage
  guide, or a gateway to a national park, World Heritage Site or ski area.
- A big city counts its metro area as itself (extent_km): Los Angeles reaches Long Beach and Pasadena, which are part
  of it rather than places of their own. A place known for tourism stays one of its own unless it is in the city's
  core (Versailles, though Paris reaches it), and so does one that rates as a trip of its own.
- National parks are kept as places to go; World Heritage Sites and famous attractions too, unless they are in a
  city kept (they are what that city has to see).

Each kept place gets a 0-100 score from its size, fame, English Wikivoyage guide and what draws tourists there, kept
with it for ranking and display, and the reason in a few words ("Ski town", "Gateway to Zion National Park").
"""

from __future__ import annotations

import math
from collections import defaultdict
from dataclasses import dataclass
from typing import Callable, Generic, Iterable, Iterator, Optional, Sequence, TypeVar

from recommendation_system.config import RecommenderConfig
from recommendation_system.config.models import DestinationListConfig
from recommendation_system.domain import LatLng, Place
from recommendation_system.geo import haversine_km
from recommendation_system.places.parsing import place_id
from recommendation_system.places.wikimedia import clean_title, is_region

SETTLEMENT = "settlement"
NATIONAL_PARK = "national_park"
WORLD_HERITAGE = "world_heritage"
ATTRACTION = "tourist_attraction"
PROTECTED_AREA = "protected_area"
SKI_AREA = "ski_area"

CITY_TIERS = ("major", "medium", "small")
RESORT_REASONS = {"ski": "Ski town", "seaside": "Seaside resort", "spa": "Spa town", "mountain": "Mountain resort",
                  "hill": "Hill station", "resort": "Resort town", "tourist": "Tourist town"}
WHS_IN_TOWN_KM = 5.0  # a World Heritage Site this close to a town's center is in it
COUNTRY_FROM_NEIGHBORS_KM = 50.0


@dataclass
class Found:
    """A place as the scan found it, with every signal the rules read."""

    qid: str
    name: str
    location: LatLng
    kind: str  # SETTLEMENT, NATIONAL_PARK, WORLD_HERITAGE, ATTRACTION, PROTECTED_AREA or SKI_AREA
    fame: int  # Wikipedia editions covering it
    population: Optional[int] = None
    country: Optional[str] = None  # ISO 3166-1 alpha-2, lowercase
    description: Optional[str] = None
    guide_chars: int = 0  # length of the English Wikivoyage guide (0: none)
    heritage: bool = False  # any heritage designation (a listed old town, a historic district)
    world_heritage: bool = False
    resort: Optional[str] = None  # a key of RESORT_REASONS when Wikidata says it is a resort town of that kind
    capital: bool = False  # a country's capital


@dataclass
class _Kept:
    found: Found
    place: Place
    own_km: float  # its own reach, without the places around it
    known_for_tourism: bool


def near_a_sight(place: Place) -> bool:
    """Whether a rated place is worth a trip mostly for a park or sight close by."""
    reason = place.worth_reason or ""
    return reason.startswith("Near ") or reason.startswith("Gateway to ")


def rate(found: Iterable[Found], config: RecommenderConfig) -> list[Place]:
    """The places worth a trip of their own, best first, each with its tier, score, reason and extent."""
    cfg = config.destinations
    region_words = config.road_trip.round_trip.exclude_descriptions
    historic_words = config.road_trip.round_trip.historic_words
    everything = [f for f in _dedupe(found)
                  if not is_region((f.description or "").lower(), region_words)
                  and "list of" not in (f.description or "").lower()]
    _fill_countries(everything)
    settlements = [f for f in everything if f.kind == SETTLEMENT and f.population]
    sights = [f for f in everything if f.kind != SETTLEMENT]
    world_heritage = _Grid([s for s in sights if s.kind == WORLD_HERITAGE and s.fame >= cfg.whs_min_fame])
    extents = _extents(settlements, cfg)
    # A World Heritage Site in a big city (Independence Hall, the Statue of Liberty) is that city's: the suburbs around
    # it are not gateways to it.
    big_cities = _Grid([f for f in settlements if (f.population or 0) >= cfg.medium_population])
    draws = _Grid([s for s in sights
                   if (s.kind == NATIONAL_PARK and s.fame >= cfg.draw_min_fame)
                   or (s.kind == WORLD_HERITAGE and s.fame >= cfg.draw_min_fame
                       and not any(haversine_km(c.location, s.location) < extents[c.qid][0]
                                   for c in big_cities.near(s.location, cfg.max_extent_km)))
                   or (s.kind == SKI_AREA and s.fame >= cfg.ski_area_min_fame)])

    kept: list[_Kept] = []
    for f in settlements:
        own, metro = extents[f.qid]
        town_like = (f.population or 0) < cfg.small_population
        whs_inside = f.world_heritage or any(
            True for _ in world_heritage.near(f.location, max(WHS_IN_TOWN_KM if town_like else 3.0, own * 0.75)))
        nearby = list(draws.near(f.location, own + cfg.draw_km))
        parks = [d for d in nearby if d.kind != SKI_AREA]
        draw = max(parks, key=lambda d: (d.kind == NATIONAL_PARK, d.fame)) if parks else None
        ski = any(d.kind == SKI_AREA and haversine_km(d.location, f.location) <= own + cfg.ski_km for d in nearby)
        historic = f.heritage or any(w in (f.description or "").lower() for w in historic_words)
        score = _score(f, whs_inside=whs_inside, near_draw=draw is not None or ski)
        tier = _tier(f, score, cfg, whs_inside=whs_inside, near_draw=draw is not None or ski)
        if tier is None:
            continue
        reason = _settlement_reason(f, tier, whs_inside, draw, ski, historic)
        kept.append(_Kept(f, _place(f, "city", tier, score, reason, metro), own,
                          bool(f.resort) or whs_inside or ski or draw is not None))

    cities = _fold(kept, cfg)
    city_grid = _Grid([p for p in cities if p.tier in CITY_TIERS], location=lambda p: p.location)
    for s in sights:
        if s.kind == SKI_AREA or s.fame < cfg.sight_min_fame:
            continue
        if s.kind != NATIONAL_PARK and any(haversine_km(s.location, c.location) < (c.extent_km or 0)
                                           for c in city_grid.near(s.location, cfg.max_extent_km)):
            continue  # a sight in a city kept is what that city has to see, not a trip of its own
        score = _sight_score(s)
        if score < cfg.sight_min_score:
            continue
        cities.append(_place(s, "national_park" if s.kind in (NATIONAL_PARK, WORLD_HERITAGE) else "tourist_attraction",
                             "sight", score, _sight_reason(s), cfg.min_extent_km))
    return sorted(cities, key=lambda p: (-(p.worth_score or 0), -p.notability, p.name))


# ---- scoring ------------------------------------------------------------------------------------------------------


def _share(value: float, low: float, high: float) -> float:
    """Where value falls between low and high on a log scale, 0..1."""
    if value <= low:
        return 0.0
    return min(1.0, math.log(value / low) / math.log(high / low))


def _voyage_points(f: Found) -> float:
    """Up to 25 for the English Wikivoyage guide, by its length: a stub is a few hundred words, a city travelers
    flock to has tens of thousands."""
    return 25 * _share(f.guide_chars, 3_000, 60_000)


def _score(f: Found, *, whs_inside: bool, near_draw: bool) -> float:
    size = 20 * _share(f.population or 0, 10_000, 10_000_000)
    fame = 30 * _share(f.fame, 30, 300)
    tourism = min(15, 8 * bool(f.resort) + 5 * f.heritage + 6 * whs_inside + 6 * near_draw)
    return round(min(100.0, size + fame + _voyage_points(f) + tourism + 10 * f.capital), 1)


def _sight_score(f: Found) -> float:
    fame = 30 * _share(f.fame, 30, 300)
    tourism = min(15, 10 * (f.kind == NATIONAL_PARK) + 10 * (f.kind == WORLD_HERITAGE or f.world_heritage)
                  + 5 * f.heritage)
    return round(min(100.0, fame + _voyage_points(f) + tourism), 1)


def _tier(f: Found, score: float, cfg: DestinationListConfig, *, whs_inside: bool, near_draw: bool) -> Optional[str]:
    pop = f.population or 0
    if pop >= cfg.major_population and f.fame >= cfg.major_min_fame:
        return "major"
    if pop >= cfg.medium_population and f.fame >= cfg.medium_min_fame:
        return "medium" if score >= cfg.medium_min_score else None
    if pop >= cfg.small_population:
        return "small" if f.fame >= cfg.small_min_fame and score >= cfg.small_min_score else None
    if f.fame < cfg.town_min_fame or score < cfg.town_min_score:
        return None  # a small place with too little going for it
    known_for_tourism = (
        bool(f.resort) or whs_inside or f.guide_chars >= cfg.town_guide_chars
        or ((near_draw or f.heritage) and f.guide_chars >= cfg.gateway_guide_chars)
    )
    return "town" if known_for_tourism else None


def _settlement_reason(f: Found, tier: str, whs_inside: bool, draw: Optional[Found], ski: bool,
                       historic: bool) -> str:
    if tier == "major":
        return "Capital city" if f.capital else "Major city"
    if tier == "town":
        if f.capital:
            return "Capital city"
        if f.resort:
            return RESORT_REASONS.get(f.resort, "Resort town")
        if whs_inside:
            return "World Heritage town"
        if draw is not None and draw.kind == NATIONAL_PARK:
            return f"Gateway to {clean_title(draw.name)}"
        if ski:
            return "Ski town"
        if historic:
            return "Historic town"
        if draw is not None:
            return f"Gateway to {clean_title(draw.name)}"
        return "Tourist town"
    if f.capital:
        return "Capital city"
    if whs_inside:
        return "World Heritage city"
    if f.resort:
        return RESORT_REASONS.get(f.resort, "Resort town").replace("town", "city")
    if historic:
        return "Historic city"
    if draw is not None and draw.kind == NATIONAL_PARK:
        return f"Near {clean_title(draw.name)}"
    return "City"


def _sight_reason(f: Found) -> str:
    if f.kind == NATIONAL_PARK:
        return "National park"
    if f.kind == WORLD_HERITAGE or f.world_heritage:
        return "World Heritage Site"
    return "Famous sight"


# ---- how far a city reaches, and what that takes in -----------------------------------------------------------


def _reach(population: float, cfg: DestinationListConfig) -> float:
    km = cfg.extent_per_million_km * math.sqrt(max(population, 0) / 1_000_000)
    return round(min(cfg.max_extent_km, max(cfg.min_extent_km, km)), 1)


def _extents(settlements: Sequence[Found], cfg: DestinationListConfig) -> dict[str, tuple[float, float]]:
    """Each settlement's (own reach, metro reach). A city's metro reach grows with the smaller places of
    cluster_min_population and up within it, as a metro area's does (three rounds: what a grown reach takes in grows
    it again), to at most max_metro_growth times its own."""
    grid = _Grid([s for s in settlements if (s.population or 0) >= cfg.cluster_min_population])
    out: dict[str, tuple[float, float]] = {}
    for s in settlements:
        pop = s.population or 0
        own = reach = _reach(pop, cfg)
        if pop >= cfg.small_population:
            for _ in range(3):
                total = pop + sum(o.population or 0 for o in grid.near(s.location, reach)
                                  if o.qid != s.qid and (o.population or 0) < pop)
                grown = min(_reach(total, cfg), round(own * cfg.max_metro_growth, 1))
                if grown <= reach:
                    break
                reach = grown
        out[s.qid] = (own, reach)
    return out


def _fold(kept: list[_Kept], cfg: DestinationListConfig) -> list[Place]:
    """The places that stay places of their own: biggest first, a place whose own area overlaps a bigger kept city's
    reach (by half of it) is part of that city, unless it rates standalone_score, or is known for tourism, and is
    outside that city's core. One in the core always is part of it (Brooklyn is New York), and so is one with the
    same name inside it (two items for one city)."""
    kept = sorted(kept, key=lambda k: (-(k.found.population or 0), -k.place.notability))
    out: list[Place] = []
    own_of: dict[str, float] = {}
    grid: dict[tuple[int, int], list[Place]] = defaultdict(list)
    for k in kept:
        place = k.place
        inside: list[tuple[Place, float]] = []
        for c in _cells_near(grid, place.location, cfg.max_extent_km * 1.5):
            km = haversine_km(c.location, place.location)
            if km < (c.extent_km or 0) + 0.5 * k.own_km:
                inside.append((c, km))
        if inside:
            if any(c.name.casefold() == place.name.casefold() for c, _ in inside):
                continue
            if any(km < own_of[c.id] * cfg.core_share for c, km in inside):
                continue
            if not k.known_for_tourism and (place.worth_score or 0) < cfg.standalone_score:
                continue
        out.append(place)
        own_of[place.id] = k.own_km
        grid[_cell(place.location)].append(place)
    return out


def _place(f: Found, primary_type: str, tier: str, score: float, reason: str, extent_km: float) -> Place:
    return Place(id=place_id(f.qid, None, None, f"wd{f.qid}"), name=clean_title(f.name), location=f.location,
                 types=(primary_type,), primary_type=primary_type, summary=f.description or None, wikidata=f.qid,
                 notability=f.fame, population=f.population, country_code=f.country, tier=tier, worth_score=score,
                 worth_reason=reason, extent_km=extent_km)


def _dedupe(found: Iterable[Found]) -> list[Found]:
    """One entry per Wikidata item: the first found, with the signals of the others merged into it."""
    by_qid: dict[str, Found] = {}
    for f in found:
        seen = by_qid.get(f.qid)
        if seen is None:
            by_qid[f.qid] = f
            continue
        if seen.kind != SETTLEMENT and f.kind == SETTLEMENT:  # a town that is also a sight is a town
            seen.kind, seen.population = f.kind, f.population
        seen.world_heritage = seen.world_heritage or f.world_heritage or f.kind == WORLD_HERITAGE
        seen.heritage = seen.heritage or f.heritage
        seen.resort = seen.resort or f.resort
        seen.capital = seen.capital or f.capital
        seen.country = seen.country or f.country
    return list(by_qid.values())


def _fill_countries(found: list[Found]) -> None:
    """A place whose country Wikidata gives no ISO code for (the Netherlands' cities, under the Kingdom) takes the
    country of the nearest place within COUNTRY_FROM_NEIGHBORS_KM that has one."""
    known = _Grid([f for f in found if f.country])
    for f in found:
        if f.country is None:
            near = min(known.near(f.location, COUNTRY_FROM_NEIGHBORS_KM),
                       key=lambda o: haversine_km(o.location, f.location), default=None)
            f.country = near.country if near is not None else None


# ---- finding what is near, fast -----------------------------------------------------------------------------------

CELL_DEG = 0.5
T = TypeVar("T")


def _cell(point: LatLng) -> tuple[int, int]:
    return math.floor(point.lat / CELL_DEG), math.floor(point.lng / CELL_DEG)


def _cells_near(grid: dict[tuple[int, int], list[T]], point: LatLng, km: float) -> Iterator[T]:
    """Everything in the grid cells that a circle of km around the point touches."""
    lat_cells = math.ceil(km / (111.2 * CELL_DEG)) + 1
    lng_cells = math.ceil(km / (111.2 * CELL_DEG * max(0.05, math.cos(math.radians(point.lat))))) + 1
    lat0, lng0 = _cell(point)
    wrap = round(360 / CELL_DEG)
    for i in range(lat0 - lat_cells, lat0 + lat_cells + 1):
        for j in range(lng0 - min(lng_cells, wrap // 2), lng0 + min(lng_cells, wrap // 2) + 1):
            yield from grid.get((i, (j + wrap // 2) % wrap - wrap // 2), ())


class _Grid(Generic[T]):
    """Places bucketed by half-degree cells, for 'what is within km of here' over tens of thousands of them."""

    def __init__(self, items: Iterable[T], location: Callable[[T], LatLng] = lambda f: f.location) -> None:
        self._location = location
        self._cells: dict[tuple[int, int], list[T]] = defaultdict(list)
        for item in items:
            self._cells[_cell(location(item))].append(item)

    def near(self, point: LatLng, km: float) -> Iterator[T]:
        for item in _cells_near(self._cells, point, km):
            if haversine_km(point, self._location(item)) <= km:
                yield item
