"""Typed shape of defaults.yaml. Validation here catches config typos at startup, not mid-request."""

from __future__ import annotations

import functools
import re

from typing import Annotated, Literal, Optional

from pydantic import BaseModel, BeforeValidator, Field, model_validator


def _parse_clock(value: object) -> object:
    """'09:30' -> 570 (minutes after midnight)."""
    if isinstance(value, str):
        hours, minutes = value.split(":")
        return int(hours) * 60 + int(minutes)
    return value


ClockMinutes = Annotated[int, BeforeValidator(_parse_clock)]


class Weights(BaseModel):
    style: float
    notability: float
    prominence: float
    completeness: float
    proximity: float
    quality: float = 0.0

    @model_validator(mode="after")
    def _normalize(self) -> "Weights":
        names = list(type(self).model_fields)
        total = sum(getattr(self, n) for n in names)
        if total <= 0:
            raise ValueError("scoring weights must sum to more than 0")
        for name in names:
            setattr(self, name, getattr(self, name) / total)
        return self


class ProminenceConfig(BaseModel):
    landmark_search: float
    tourist_attraction_type: float


class LimitedCategory(BaseModel):
    """A category a trip gets only a little of (scoring.limited_categories): only its famous places, and a few."""
    # Wikipedia editions a place needs to be planned at all (a must-visit always is).
    min_notability: int = Field(ge=0)
    # At most one for every this many days of the trip (rounded up: a 1-3 day trip gets one), the most famous first.
    per_days: int = Field(ge=1)
    # World-famous ones (St Peter's, the Pantheon, Notre-Dame) are planned whatever the cap; they count toward it.
    iconic_notability: int = Field(ge=0)


class ScoringConfig(BaseModel):
    threshold: float
    weights: Weights
    prominence: ProminenceConfig
    require_style_match: bool
    notability_cap: int
    prior_mean: float
    prior_votes: float
    primary_type_affinity: float
    secondary_type_affinity: float
    max_reasons: int
    strong_notability: int
    limited_categories: dict[str, LimitedCategory] = {}


class MealWeights(BaseModel):
    local_cuisine: float
    notability: float
    completeness: float
    independent: float
    proximity: float
    quality: float = 0.0

    @model_validator(mode="after")
    def _normalize(self) -> "MealWeights":
        names = list(type(self).model_fields)
        total = sum(getattr(self, n) for n in names)
        if total <= 0:
            raise ValueError("meal scoring weights must sum to more than 0")
        for name in names:
            setattr(self, name, getattr(self, name) / total)
        return self


class MealScoringConfig(BaseModel):
    threshold: float
    weights: MealWeights
    quality_floor: float
    notability_cap: int
    generic_types: list[str]
    chain_min_branches: int


class SelectionConfig(BaseModel):
    diversity_penalty: float
    suggestions_in_response: int


class PaceProfile(BaseModel):
    activities_per_day: int


class DayConfig(BaseModel):
    wake: ClockMinutes
    sleep: ClockMinutes
    buffer_min: int
    # After a flight lands: getting off it, through the airport and to the hotel, before the day's first plans.
    arrival_buffer_min: int = 90


class ScheduleConfig(BaseModel):
    # A visit this short can go before a day's pillar while the pillar isn't open yet (scheduling/stay.py).
    quick_visit_min: int = 30
    max_wait_min: int
    open_check_step_min: int
    meal_search_km: float
    bubbles_per_day_zone: float
    split_bubble_highlight_days: float


class MealWindow(BaseModel):
    earliest: ClockMinutes
    latest: ClockMinutes
    duration_min: int
    categories: list[str]


class MealsConfig(BaseModel):
    breakfast: MealWindow
    lunch: MealWindow
    dinner: MealWindow
    avoid_types: list[str] = []

    def windows(self) -> list[tuple[str, MealWindow]]:
        return [("Breakfast", self.breakfast), ("Lunch", self.lunch), ("Dinner", self.dinner)]

    @property
    def categories(self) -> list[str]:
        """Every category reserved for meals."""
        return list(dict.fromkeys(c for _, w in self.windows() for c in w.categories))


class CategoryConfig(BaseModel):
    label: str
    duration_min: int
    types: list[str]
    type_suffixes: list[str] = []


class VisitKindRule(BaseModel):
    """Places whose one-line description or name calls them one of `kinds` take `minutes` to see."""

    minutes: int
    kinds: list[str]


class VisitMinutesConfig(BaseModel):
    """How long a visit takes, finer than its category: by what the place is (a statue is seen in minutes, a museum
    takes hours). The first kind rule matching the place's description or name wins, for the categories in
    `kind_categories`; else its primary type's minutes; else its category's duration_min."""

    kind_categories: list[str] = Field(default_factory=list)
    by_kind: list[VisitKindRule] = Field(default_factory=list)
    by_type: dict[str, int] = Field(default_factory=dict)


@functools.lru_cache(maxsize=256)
def _kind_pattern(kinds: tuple[str, ...]) -> "re.Pattern[str]":
    return re.compile(r"\b(?:" + "|".join(re.escape(k) for k in sorted(kinds, key=len, reverse=True)) + r")s?\b",
                      re.IGNORECASE)


class StyleConfig(BaseModel):
    label: str
    categories: list[str]


class SearchConfig(BaseModel):
    bubble_reference_span_km: float
    bubble_reference_radius_km: float
    bubble_size_exponent: float
    min_bubble_radius_km: float
    min_span_km: float
    default_span_km: float
    max_span_km: float
    landmark_radius_km: float
    landmark_sorts: list[Literal["distance", "relevance"]]
    area_types: list[str]
    area_categories: list[str]
    park_suffix: str
    photon_area_tags: list[str]
    autocomplete_timeout_s: float
    geoapify_autocomplete_wait_s: float
    max_bubbles_per_stop: int
    max_landmark_searches_per_stop: int
    deadline_s: float
    landmark_grace_s: float
    long_trip_deadline_s: float = 5.0
    max_place_searches: int = 36
    stop_search_share: float = 0.7
    min_bubbles_per_stop: int = 2
    geoapify_requests_per_second: float = 4.5
    max_deadline_s: float = 12.0
    long_trip_km: float = 1000.0
    max_activity_results: int
    max_meal_results: int
    max_types_per_call: int
    max_radius_km: float
    concurrency: int
    timeout_s: float
    excluded_buffer_km: float = 3.0  # kept off the trip around an excluded place, beyond its own bounds


class RoundTripConfig(BaseModel):
    """How a round trip finds a distinct way home (search/round_trip.py)."""

    # An anchor must be worth a trip of its own: this many Wikipedia editions cover it (a national park ~45, a
    # city ~100, a small museum 3). Settlements also need min_population.
    min_notability: int = 40
    min_population: int = 50000
    min_sight_notability: int = 30  # parks and sights are places to go by nature: a lower bar than a city's
    # Where the stored destination list has nothing near (it is worldwide, so out at sea, or with no list at all), a
    # live Wikidata search for the way home is slow and often fails. Off: a round trip there comes home by the same
    # route (with different stops on the way back), without any search. On: search live.
    search_outside_stored_regions: bool = False
    # The anchor query: one wide Wikidata search centered between the turning point and home.
    search_radius_ratio: float = 0.6  # of the way home
    min_search_radius_km: float = 80
    max_search_radius_km: float = 450
    query_timeout_s: float = 12  # each of the two queries; a dense area then retries over half the radius
    # What makes an anchor a distinct way home: not much longer than going straight, off the straight line
    # (a share of the way home, and at least min_offset_km), and between the two ends rather than past one.
    max_return_ratio: float = 1.5
    # The way home heads home: an anchor is no further from the start than the destination is, plus at most this share.
    max_farther_than_destination: float = 0.10
    min_offset_ratio: float = 0.12
    min_offset_km: float = 35
    min_along_ratio: float = 0.15
    # The way home must not be the road out again: an anchor at least the offset above from the road actually driven
    # out (not only the straight line), and the road home through it, once routed, within overlap_km of the road out
    # for at most max_return_overlap of its length (some sharing near home and the turning point is unavoidable). The
    # best anchor_route_checks anchors are routed in turn; when none passes, the way home is the same road.
    overlap_km: float = 8
    max_return_overlap: float = 0.35
    anchor_route_checks: int = 3
    # Several of the traveler's own locations: a circular route exists when the best tour's way back bows away from
    # the way out by at least this share of its length.
    loop_min_separation: float = 0.12
    # A round trip with no destination added gets one chosen for it, as far out as the days and the daily drive allow
    # (at most max_destination_reach_km, at least min_destination_reach_km), nearer the far end of that.
    max_destination_reach_km: float = 700
    min_destination_reach_km: float = 120
    road_speed_kmh: float = 75
    # A road driven twice (the way home retraces the way out) gives each pass its own places; two stretches of the route
    # closer together than this along it are one pass.
    pass_gap_km: float = 60
    max_loop_stops: int = 7  # tried in every order up to this many; more use a nearest-neighbor tour, improved
    keep_user_order_within: float = 1.02  # the traveler's own order stays when it's this close to the best tour
    # Which cities are worth routing home through. A big one has plenty to do. A smaller one (min_population and up)
    # only if something draws people to it: a historic center (its description says so, or historic_words), a
    # national park or famous sight within sight_near_km (found by the same search), or fame of its own.
    large_city_population: int = 250000
    interesting_city_notability: int = 90
    sight_near_km: float = 25
    historic_words: list[str] = ["historic", "ancient", "medieval", "old town", "unesco", "world heritage", "colonial",
                                 "roman", "castle", "abbey", "cathedral"]
    # Wikidata classes worth a trip of their own wherever they are, if famous enough (national park, protected area,
    # tourist attraction, World Heritage Site). Towns and cities are not listed: only those with min_population
    # qualify, however many editions cover a small one.
    classes: list[str] = ["Q46169", "Q473972", "Q570116", "Q9259"]
    # Entries whose description's head noun is one of these are regions, not places to go (a county has 59 editions).
    exclude_descriptions: list[str] = ["county", "state", "province", "region", "district", "prefecture", "department",
                                       "country", "territory", "continent", "administrative", "canton", "parish",
                                       "federal", "autonomous", "metropolitan"]

class EnRouteConfig(BaseModel):
    """Cities worth a stop just off a road trip's route, added as stops when the trip has days to spare
    (search/en_route.py)."""
    enabled: bool = True
    min_route_km: float = 400            # shorter drives pass nothing far enough from both ends to be its own stop
    # Spare days needed for each city added: its night, and the day a drive cut in two can cost.
    days_per_city: int = 3
    # Spare days kept for the traveler's own stops first: a city on the way never shortens the stay they came for.
    keep_spare_days: int = 2
    max_cities: int = 3
    max_off_route_km: float = 30         # on the way: at most this far off the road
    min_gap_from_stops_km: float = 120   # not a suburb of a stop the trip already has
    min_gap_km: float = 200              # and well apart from each other
    search_every_km: float = 150         # the stored list is searched in circles along the route, this far apart
    search_radius_km: float = 110
    max_bubbles: int = 3                 # an added city's search: this many bubbles (not max_bubbles_per_stop)


class RoadTripConfig(BaseModel):
    route_resolution_km: float
    max_drive_hours_per_day: float
    min_drive_hours_per_day: float
    min_days_per_stop: int
    attractiveness_top_k: int
    stop_every_min: dict[str, int]
    min_stop_score: float
    max_stop_min: int
    max_highlight_stop_min: int
    detour_kmh: float
    origin_activities: int
    origin_activity_options: int
    destination_activities: int
    quick_stop_max_drive_min: float = 150  # a stop this close to where the day starts can be a same-day visit
    quick_stop_activities: int = 3  # sights at such a stop before the night there
    always_styles: list[str]
    route_query_every_km: float
    max_route_landmark_searches: int
    max_corridor_circles: int
    max_lodging_searches: int
    meal_timing_penalty_per_hour: float
    meal_flex_min: int
    lodging_every_km: float
    lodging_types: list[str]
    overnight_flex_min: float
    # A drive this much over the daily maximum (in all) is one long day rather than a full day and a stub.
    drive_overrun_min: float = 60
    # On a driving day too full for its stops at their usual length: each is a quick one instead (a highlight a
    # little longer), so the day keeps some rather than none.
    short_stop_min: int = 30
    short_highlight_stop_min: int = 60
    # Splitting a drive over days: as far as the daily maximum each day, unless that leaves the last day less than
    # this share of a full day's drive; then the days drive equally.
    min_last_drive_share: float = 0.35
    town_radius_km: float
    # Breakfast after a night on the road: no further back the way the trip came than this (a few miles from where
    # it slept), and with nothing in town, at most this far ahead on the road (eaten on the way).
    breakfast_behind_km: float = 5
    breakfast_ahead_km: float = 40
    scenic_max_extra_time: float
    scenic_probe_every_km: float
    scenic_max_probes: int = 12  # landmark searches per leg to compare its alternative roads by, all of them together
    round_trip: RoundTripConfig = RoundTripConfig()
    en_route: EnRouteConfig = EnRouteConfig()


class KeywordRule(BaseModel):
    type: str
    keywords: list[str]


class SourcesConfig(BaseModel):
    geoapify_types: dict[str, list[str]]
    geoapify_require_wikidata: list[str]
    wikipedia_famous_only: list[str]
    landmark_famous_notability: int
    wikipedia_exclude: list[str]
    wikipedia_gone: list[str]
    # Places that no longer exist or are on the blocklist (places/unsuitable.py): words in a name marking it closed,
    # closures in an article's opening, the kinds a first sentence's "was a ..." is about, and the blocklist.
    place_gone_name_words: list[str] = Field(default_factory=lambda: ["closed", "permanently closed", "defunct",
                                                                        "demolished"])
    place_gone_phrases: list[str] = Field(default_factory=list)
    place_gone_kinds: list[str] = Field(default_factory=list)
    blocked_place_phrases: list[str] = Field(default_factory=list)
    blocked_place_wikidata: list[str] = Field(default_factory=list)
    wikipedia_extra_types: dict[str, list[str]]
    wikipedia_location_words: list[str]
    landmark_merge_m: float
    wikipedia_types: list[KeywordRule]
    landmark_min_notability: int
    landmark_fame_lookups: int
    osm_fame_lookups: bool
    local_cuisines: dict[str, list[str]]

    def geoapify_categories(self, types: list[str]) -> list[str]:
        """Geoapify categories to search for these Waypoint types, in order, without repeats."""
        return list(dict.fromkeys(c for t in types for c in self.geoapify_types.get(t, [])))


class TravelConfig(BaseModel):
    detour_factor: float
    walk_max_km: float
    walk_kmh: float
    city_drive_kmh: float
    round_to_min: int


class LimitsConfig(BaseModel):
    max_trip_days: int
    max_stops: int


class ScaledDistance(BaseModel):
    """ratio * a size (km), kept within [min_km, max_km]."""

    ratio: float = Field(ge=0)
    min_km: float = Field(ge=0)
    max_km: float = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> "ScaledDistance":
        if self.min_km > self.max_km:
            raise ValueError("min_km must not exceed max_km")
        return self

    def of(self, size_km: float) -> float:
        return min(self.max_km, max(self.min_km, self.ratio * size_km))


class OffPathRange(BaseModel):
    """What the traveler may pick for preferences.detourKm on one trip type, and what they get by default."""

    default_km: float = Field(ge=0)
    min_km: float = Field(ge=0)
    max_km: float = Field(gt=0)

    @model_validator(mode="after")
    def _ordered(self) -> "OffPathRange":
        if not self.min_km <= self.default_km <= self.max_km:
            raise ValueError("off_path needs min_km <= default_km <= max_km")
        return self


class OffPathConfig(BaseModel):
    road_trip: OffPathRange
    destination: OffPathRange

    def of(self, trip_type: str) -> OffPathRange:
        return self.road_trip if trip_type == "road_trip" else self.destination


class MustVisitConfig(BaseModel):
    max_places: int = Field(gt=0)
    destination_buffer: ScaledDistance
    road_trip_off_route: ScaledDistance
    search_results: int = Field(gt=0, le=20)
    settlement_tags: list[str]  # Photon / OSM key=value
    settlement_categories: list[str]  # Geoapify categories (matched as parents)
    excluded_tags: list[str]  # search results never offered (OSM key=value, or a bare key)


class PriceRule(BaseModel):
    """Entry for one person, USD at US prices: `price` normally, `famous_price` for famous places when set."""

    price: float = Field(ge=0)
    famous_price: Optional[float] = Field(default=None, ge=0)


class BudgetConfig(BaseModel):
    """What a trip costs and how the plan is fitted to the traveler's budget (budget/ in the package)."""

    price_index: dict[str, float]
    default_price_index: float = Field(gt=0)
    activity_prices: dict[str, PriceRule]
    type_prices: dict[str, PriceRule]
    famous_notability: int
    free_kinds: list[str]
    paid_kinds: dict[str, float]
    paid_price: float = Field(ge=0)
    meal_prices: dict[Literal["breakfast", "lunch", "dinner"], float]
    meal_type_multipliers: dict[str, float]
    famous_meal_multiplier: float
    chain_meal_multiplier: float
    placeholder_meal_multiplier: float
    flight_base_usd: float = Field(ge=0)
    flight_usd_per_km: float = Field(ge=0)
    flight_min_km: float = Field(ge=0)
    ground_usd_per_km: float = Field(ge=0)
    fuel_usd_per_km: float = Field(ge=0)
    local_transit_per_day: float = Field(ge=0)
    lodging_per_night_usd: float = Field(default=150.0, ge=0)
    fit_strengths: list[float]
    price_reference_usd: float = Field(gt=0)
    cost_penalty_cap: float = Field(gt=0)
    min_per_day_usd: float = Field(ge=0)
    usd_per_currency: dict[str, float]
    currency_symbols: dict[str, str]

    @model_validator(mode="after")
    def _check(self) -> "BudgetConfig":
        if self.fit_strengths != sorted(self.fit_strengths) or any(s <= 0 for s in self.fit_strengths):
            raise ValueError("budget.fit_strengths must be positive and increasing")
        unknown = set(self.currency_symbols.values()) - self.usd_per_currency.keys()
        if unknown:
            raise ValueError(f"budget.currency_symbols references unknown currencies {sorted(unknown)}")
        return self

    def index_of(self, country_code: Optional[str]) -> float:
        return self.price_index.get((country_code or "").lower(), self.default_price_index)


class DestinationListConfig(BaseModel):
    """Which places the stored destination list keeps, as worth a trip of their own, and how each is rated
    (places/destination_rules.py, run by scripts/refresh_destinations.py). Fame is how many Wikipedia editions cover a
    place (Wikidata sitelinks); an English Wikivoyage guide, and how long it is, is the sign travelers go there."""

    # Cities, by population and fame: globally recognized cities of a million and up, then medium and small ones.
    major_population: int = 1_000_000
    major_min_fame: int = 100
    medium_population: int = 350_000
    medium_min_fame: int = 50
    medium_min_score: float = 25
    small_population: int = 100_000
    small_min_fame: int = 40
    # A medium or small city with nothing to go for (no guide, no fame, nothing near) is a place people live in, not
    # one to visit: kept only from these scores (0-100). A major city needs no score: it is globally recognized.
    small_min_score: float = 30
    # Below small_population, a place is kept only when it is known for tourism: a resort town (Wikidata's class),
    # a World Heritage Site in town, a long English Wikivoyage guide (town_guide_chars), or a gateway to a national
    # park, World Heritage Site or ski area (draw_km away) with at least a short guide (gateway_guide_chars) - and
    # then only with town_min_fame and a score of town_min_score.
    town_min_fame: int = 40
    town_min_score: float = 20
    town_guide_chars: int = 15_000
    gateway_guide_chars: int = 5_000
    draw_km: float = 25
    ski_km: float = 12  # a ski town has the slopes at hand: a ski area this close, not in the next valley
    # What makes a place a draw for the towns around it: a national park or World Heritage Site this famous, or a ski
    # area (they rarely have many editions: Telluride's has three). A World Heritage Site in a town (its historic
    # center) counts from whs_min_fame: those entries are seldom famous themselves, the town is.
    draw_min_fame: int = 30
    ski_area_min_fame: int = 3
    whs_min_fame: int = 10
    # Parks, World Heritage Sites and famous attractions are kept as places to go themselves at this fame and score.
    sight_min_fame: int = 30
    sight_min_score: float = 10
    # How far a city reaches: extent_per_million_km x sqrt(population in millions), the population counting the
    # places around it (cluster_min_population and up) that fall within that reach, as a metro area does - up to
    # max_metro_growth times the city's own reach, between min_extent_km and max_extent_km.
    extent_per_million_km: float = 20
    cluster_min_population: int = 50_000
    min_extent_km: float = 3
    max_extent_km: float = 75
    max_metro_growth: float = 1.6
    # A place whose own area overlaps a bigger city's reach (by half its own) is part of that city (Irving is Dallas),
    # unless it rates standalone_score on its own or is known for tourism (a resort, a World Heritage town, a ski
    # town, a gateway to a park): Versailles and Hakone are trips of their own though Paris and Yokohama reach them.
    # In the city's core (core_share of its own reach) a place always is part of it: Brooklyn is New York.
    standalone_score: float = 55
    core_share: float = 0.5


class SuggestedPlacesConfig(BaseModel):
    """The places worth a stop of their own suggested for a trip to add (search/suggested_places.py), found when the
    plan is made and stored with it. All from the stored destination list, by distance alone: no searches."""

    # A destination trip flies to its extra destinations: anything within this of any of its destinations (600 mi).
    destination_radius_km: float = 966
    # A road trip: places whose edge is at most this far off the road (its stops and each night's town, in order)...
    off_route_km: float = 50
    route_search_every_km: float = 150
    route_search_radius_km: float = 110
    # ...and the very best (top_min_score and up) within top_radius_km of any of those points (200 mi).
    top_min_score: float = 50
    top_radius_km: float = 322
    # Not the trip's own places again, nor a city whose own area takes one in.
    min_gap_from_stops_km: float = 40
    limit: int = 25
    # Ranking: the place's rating (0-100 counts 0-5), less this much per km away (from the nearest destination; off the
    # road on a road trip), so a famous city far off doesn't crowd out a good one close by.
    destination_penalty_per_km: float = 0.001
    road_penalty_per_km: float = 0.005


class WeatherRulesConfig(BaseModel):
    """How a day's weather shapes its plan (scheduling/weather_rules.py, stay.py, day_clock.py). Typical days (past
    the forecast) never move or block anything; only a forecast or a developer's override does. Not part of the
    search fingerprint or any place's score."""

    # A forecast date at least this likely to rain trades its outdoor-heavy day for a drier date's indoor one.
    swap_rain_chance: float = 60.0
    # A forecast hour is rainy when it's at least this likely and brings at least this much rain (app weather.py).
    rainy_hour_chance: float = 50.0
    rainy_hour_mm: float = 0.2
    # A place that needs daylight ends at least this long before sunset.
    daylight_margin_min: int = 30
    # Needs daylight: these categories, except places of the excluded types (a visitor center is indoors).
    daylight_categories: list[str] = Field(default_factory=lambda: ["park", "nature", "beach", "viewpoint"])
    indoor_types: list[str] = Field(default_factory=lambda: ["visitor_center"])
    # Outdoor: the daylight places, these categories and types, and landmarks whose one-line summary or name names
    # an outdoor kind. Museums only by the open-air kinds: a "memorial museum" is indoors.
    outdoor_categories: list[str] = Field(default_factory=lambda: ["plaza"])
    outdoor_types: list[str] = Field(default_factory=lambda: ["public_art"])
    outdoor_landmark_categories: list[str] = Field(default_factory=lambda: ["landmark"])
    outdoor_kinds: list[str] = Field(default_factory=lambda: [
        "statue", "fountain", "monument", "memorial", "bridge", "square", "ruins", "pier", "castle", "fortress",
        "cemetery", "sculpture", "sculpture garden", "statue garden", "stamp battery"])
    outdoor_museum_kinds: list[str] = Field(default_factory=lambda: ["open-air museum", "open air museum"])
    # Of those, the ones best seen in daylight (grounds that close or go dark), like the daylight categories.
    daylight_kinds: list[str] = Field(default_factory=lambda: [
        "fortress", "cemetery", "ruins", "sculpture garden", "statue garden", "open-air museum", "open air museum"])


class RecommenderConfig(BaseModel):
    version: str
    scoring: ScoringConfig
    meal_scoring: MealScoringConfig
    selection: SelectionConfig
    pace: dict[str, PaceProfile]
    day: DayConfig
    schedule: ScheduleConfig
    meals: MealsConfig
    categories: dict[str, CategoryConfig]
    default_category_duration_min: int
    visit_minutes_rules: VisitMinutesConfig = Field(default_factory=VisitMinutesConfig, alias="visit_minutes")
    # category -> the hours its places usually keep, in OSM's opening_hours format, for places whose own hours
    # aren't known (domain.Place.usual_periods). Categories left out stay "open whenever" when unknown.
    usual_hours: dict[str, str] = Field(default_factory=dict)
    styles: dict[str, StyleConfig]
    default_styles: list[str]
    # category -> the one style its visits count toward when a trip's styles are worked out from its plan
    # (recommendation_system/trip_styles.py), for a trip made without choosing any. Each category counts once, so
    # broad styles that share categories (history, cities, roadside...) don't all tie with the specific ones.
    inferred_styles: dict[str, str] = Field(default_factory=dict)
    search: SearchConfig
    road_trip: RoadTripConfig
    off_path: OffPathConfig
    sources: SourcesConfig
    travel: TravelConfig
    limits: LimitsConfig
    must_visit: MustVisitConfig
    budget: BudgetConfig
    destinations: DestinationListConfig = Field(default_factory=DestinationListConfig)
    suggested_places: SuggestedPlacesConfig = Field(default_factory=SuggestedPlacesConfig)
    weather: WeatherRulesConfig = Field(default_factory=WeatherRulesConfig)

    @model_validator(mode="after")
    def _check_references(self) -> "RecommenderConfig":
        for name, style in self.styles.items():
            unknown = set(style.categories) - self.categories.keys()
            if unknown:
                raise ValueError(f"style {name!r} references unknown categories {sorted(unknown)}")
        unknown = set(self.meals.categories) - self.categories.keys()
        if unknown:
            raise ValueError(f"meals reference unknown categories {sorted(unknown)}")
        unknown = set(self.default_styles) - self.styles.keys()
        if unknown:
            raise ValueError(f"default_styles references unknown styles {sorted(unknown)}")
        unknown = set(self.inferred_styles) - self.categories.keys()
        if unknown:
            raise ValueError(f"inferred_styles references unknown categories {sorted(unknown)}")
        unknown = set(self.inferred_styles.values()) - self.styles.keys()
        if unknown:
            raise ValueError(f"inferred_styles references unknown styles {sorted(unknown)}")
        unknown = set(self.road_trip.always_styles) - self.styles.keys()
        if unknown:
            raise ValueError(f"road_trip.always_styles references unknown styles {sorted(unknown)}")
        unknown = set(self.budget.activity_prices) - self.categories.keys() - {"other"}
        if unknown:
            raise ValueError(f"budget.activity_prices references unknown categories {sorted(unknown)}")
        return self

    def category_of(self, primary_type: Optional[str], types: tuple[str, ...]) -> str:
        """Category from the primary type (exact, then suffix), else from the other types; 'other' if none."""
        if primary_type:
            for name, cat in self.categories.items():
                if primary_type in cat.types:
                    return name
            for name, cat in self.categories.items():
                if any(primary_type.endswith(suffix) for suffix in cat.type_suffixes):
                    return name
        # Secondary types never make a place a meal spot: a hotel that also lists "restaurant"
        # is still a hotel, not somewhere to send people for dinner.
        meal_categories = set(self.meals.categories)
        for place_type in types:
            for name, cat in self.categories.items():
                if place_type in cat.types and name not in meal_categories:
                    return name
        return "other"

    def duration_of(self, category: str) -> int:
        cat = self.categories.get(category)
        return cat.duration_min if cat else self.default_category_duration_min

    def visit_minutes(self, category: str, primary_type: Optional[str] = None, summary: Optional[str] = None,
                      name: Optional[str] = None) -> int:
        """How long seeing this place takes (visit_minutes): a monument a quarter of an hour, a castle an hour and a
        half, a museum its category's two hours."""
        vm = self.visit_minutes_rules
        if category in vm.kind_categories:
            for text in (summary, name):
                if not text:
                    continue
                for rule in vm.by_kind:
                    if _kind_pattern(tuple(rule.kinds)).search(text):
                        return rule.minutes
        if primary_type and primary_type in vm.by_type:
            return vm.by_type[primary_type]
        return self.duration_of(category)

    def style_types(self, style: str) -> list[str]:
        """Waypoint types searched for a style: the union of its categories' types, in order."""
        seen: dict[str, None] = {}
        for category in self.styles[style].categories:
            for place_type in self.categories[category].types:
                seen[place_type] = None
        return list(seen)

    def meal_types(self) -> list[str]:
        return [t for c in self.meals.categories for t in self.categories[c].types]
