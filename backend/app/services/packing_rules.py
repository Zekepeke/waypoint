"""Suggested packing items for a trip (Sprint 3, Story 4), picked by rules from what the trip is: its weather, the
kinds of places it visits, how long it is, and whether it drives or flies. Deterministic, with no LLM and no lookups:
the same trip always gets the same list, in the same order.

`build_context` reads a trip and its plan into a `PackingContext`; `suggest` runs the rule table (RULES) over it.
Each rule names one item and says when it's needed and why ("Rain likely on Day 2 (60%)"). A rule's `key` is the
item's identity across regenerations (services/packing.py merges a new run into the stored list by it), so a key
must never be reused for a different item.

Personal items (a toothbrush, a rain jacket) default to "everyone": each member packs their own. Shared ones (the
car charger, the first-aid kit) default to nobody, for the group to divide up.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from math import ceil
from typing import Literal, Optional

from app.schemas.trips import TripOut
from recommendation_system.schemas import Day
from recommendation_system.schemas.responses import TripPlanResponse

PackingCategory = Literal["Clothing", "Toiletries", "Health", "Electronics", "Documents", "Gear", "Misc"]
CATEGORIES: tuple[PackingCategory, ...] = ("Clothing", "Toiletries", "Health", "Electronics", "Documents", "Gear", "Misc")

# Whose trip it is: a stop in another country means passports and plug adapters. Waypoint doesn't store a traveler's
# home country yet, so this is the team's (a member's passport country would replace it).
HOME_COUNTRY = "us"

RAIN_LIKELIHOOD = 50  # % chance of precipitation that makes a day rainy
COOL_F = 55  # a night this cold needs a warm layer
FREEZING_F = 32  # ... a winter coat, gloves and a hat
BITTER_F = 25  # ... thermals
WARM_F = 75  # a day this warm: sunglasses
HOT_F = 80  # ... sunscreen
VERY_HOT_F = 85  # ... a sun hat and a water bottle
LONG_DRIVE_MINUTES = 240  # a driving day this long: a travel pillow
LONG_TRIP_DAYS = 7  # a trip this long: do laundry rather than pack a week of clothes
MAX_DAILY_CLOTHES = 10  # underwear and socks: past this, wash

HIKING_TYPES = frozenset({"hiking_area", "national_park", "state_park"})
SWIM_TYPES = frozenset({"water_park"})
SKI_TYPES = frozenset({"ski_resort"})

_RAIN_WORDS = ("rain", "drizzle", "thunderstorm", "showers")


@dataclass(frozen=True)
class DayConditions:
    """One plan day's weather, in °F. Any field can be missing (no forecast, weather turned off)."""

    day_number: int  # 1-based, as the traveler sees it
    max_temperature: Optional[float] = None
    min_temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    condition: Optional[str] = None
    is_historical_average: bool = False

    @property
    def snowy(self) -> bool:
        return "snow" in (self.condition or "").lower()

    @property
    def rainy(self) -> bool:
        condition = (self.condition or "").lower()
        if any(word in condition for word in _RAIN_WORDS) and not self.snowy:
            return True
        return (self.precipitation_likelihood or 0) >= RAIN_LIKELIHOOD and not self.snowy


@dataclass(frozen=True)
class PackingContext:
    """What the rules look at. Built from a trip and its plan by `build_context`, or directly in tests."""

    trip_type: str = "destination"  # "destination" | "road_trip"
    days: int = 1
    weather: tuple[DayConditions, ...] = ()
    categories: frozenset[str] = frozenset()  # the plan's visit categories (config/defaults.yaml `categories`)
    place_types: frozenset[str] = frozenset()  # the plan's visits' place types (hiking_area, ski_resort, ...)
    # A visit's name for each category and place type, the first one in the plan: what reasons point to.
    example_places: Mapping[str, str] = field(default_factory=dict)
    visit_count: int = 0
    has_flight: bool = False
    countries: frozenset[str] = frozenset()  # lower-case ISO codes of the plan's stops
    longest_drive_minutes: int = 0

    @property
    def nights(self) -> int:
        return max(self.days - 1, 0)

    @property
    def is_road_trip(self) -> bool:
        return self.trip_type == "road_trip"

    @property
    def is_international(self) -> bool:
        return any(code != HOME_COUNTRY for code in self.countries)

    def visits(self, *categories: str, types: Iterable[str] = ()) -> bool:
        """Whether the plan visits a place of any of these categories or place types."""
        return bool(self.categories.intersection(categories) or self.place_types.intersection(types))

    def example(self, *keys: str) -> Optional[str]:
        """The first named visit among these categories or place types, in the order given."""
        return next((self.example_places[k] for k in keys if k in self.example_places), None)


@dataclass(frozen=True)
class Suggestion:
    rule_key: str
    name: str
    category: PackingCategory
    quantity: int
    reason: str
    default_assignee: Optional[Literal["everyone"]]  # "everyone" = each member brings one; None = the group decides


Reason = Callable[[PackingContext], Optional[str]]


@dataclass(frozen=True)
class Rule:
    key: str
    name: str
    category: PackingCategory
    when: Reason  # why the item's needed on this trip, or None when it isn't
    quantity: Callable[[PackingContext], int] = lambda ctx: 1
    shared: bool = False


# ---- what the rules ask of the weather ---------------------------------------------------------------------------


def _day_list(days: Iterable[DayConditions]) -> str:
    numbers = [d.day_number for d in days]
    if len(numbers) == 1:
        return f"Day {numbers[0]}"
    if len(numbers) <= 3:
        return "Days " + ", ".join(str(n) for n in numbers[:-1]) + f" and {numbers[-1]}"
    return f"{len(numbers)} days"


def _season_note(days: Iterable[DayConditions]) -> str:
    """Days past the forecast window carry seasonal estimates: say so rather than sound like a forecast."""
    return " (typical for the season)" if all(d.is_historical_average for d in days) else ""


def _rain(ctx: PackingContext) -> Optional[str]:
    rainy = [d for d in ctx.weather if d.rainy]
    if not rainy:
        return None
    chance = max((d.precipitation_likelihood or 0) for d in rainy)
    chance_note = f" ({chance:.0f}% chance)" if chance >= RAIN_LIKELIHOOD else ""
    return f"Rain likely on {_day_list(rainy)}{chance_note}{_season_note(rainy)}"


def _snow(ctx: PackingContext) -> Optional[str]:
    snowy = [d for d in ctx.weather if d.snowy]
    return f"Snow expected on {_day_list(snowy)}{_season_note(snowy)}" if snowy else None


def _low_below(limit: float) -> Reason:
    def reason(ctx: PackingContext) -> Optional[str]:
        cold = [d for d in ctx.weather if d.min_temperature is not None and d.min_temperature <= limit]
        if not cold:
            return None
        low = min(d.min_temperature for d in cold if d.min_temperature is not None)
        return f"Lows around {low:.0f}°F on {_day_list(cold)}{_season_note(cold)}"

    return reason


def _high_above(limit: float) -> Reason:
    def reason(ctx: PackingContext) -> Optional[str]:
        hot = [d for d in ctx.weather if d.max_temperature is not None and d.max_temperature >= limit]
        if not hot:
            return None
        high = max(d.max_temperature for d in hot if d.max_temperature is not None)
        return f"Highs up to {high:.0f}°F on {_day_list(hot)}{_season_note(hot)}"

    return reason


def _first(*reasons: Reason) -> Reason:
    """The first of these reasons that applies."""

    def reason(ctx: PackingContext) -> Optional[str]:
        return next((r for r in (rule(ctx) for rule in reasons) if r), None)

    return reason


# ---- what the rules ask of the places ----------------------------------------------------------------------------


def _visiting(label: str, *categories: str, types: Iterable[str] = ()) -> Reason:
    """'<label> <the first such place>' when the plan visits one."""
    type_keys = tuple(types)

    def reason(ctx: PackingContext) -> Optional[str]:
        if not ctx.visits(*categories, types=type_keys):
            return None
        place = ctx.example(*type_keys, *categories)
        return f"{label} {place}" if place else f"{label} on this trip"

    return reason


def _always(text: str) -> Reason:
    return lambda ctx: text


def _when(test: Callable[[PackingContext], bool], text: Callable[[PackingContext], str]) -> Reason:
    return lambda ctx: text(ctx) if test(ctx) else None


def _per_day(ctx: PackingContext) -> int:
    return min(max(ctx.days, 1), MAX_DAILY_CLOTHES)


def _per_day_reason(ctx: PackingContext) -> str:
    if ctx.days > MAX_DAILY_CLOTHES:
        return f"Enough for {MAX_DAILY_CLOTHES} days; plan to do laundry"
    return f"One for each of the trip's {ctx.days} day{'s' if ctx.days != 1 else ''}"


# ---- the rule table ----------------------------------------------------------------------------------------------
# Order is the order items are listed in within a category. Keys are stable ids: never rename or reuse one.

RULES: tuple[Rule, ...] = (
    # Every trip
    Rule("underwear", "Underwear", "Clothing", _per_day_reason, quantity=_per_day),
    Rule("socks", "Socks", "Clothing", _per_day_reason, quantity=_per_day),
    Rule("shirts", "Shirts or tops", "Clothing", _always("A fresh one for most days"),
         quantity=lambda ctx: min(max(ctx.days, 1), 7)),
    Rule("pants", "Pants or shorts", "Clothing", _always("Rewearable a couple of days each"),
         quantity=lambda ctx: min(max(ceil(ctx.days / 2), 1), 4)),
    Rule("sleepwear", "Sleepwear", "Clothing", _when(lambda ctx: ctx.nights >= 1,
                                                      lambda ctx: f"{ctx.nights} night{'s' if ctx.nights != 1 else ''} away")),
    Rule("walking_shoes", "Comfortable walking shoes", "Clothing",
         _when(lambda ctx: ctx.visit_count > 0, lambda ctx: f"{ctx.visit_count} places to see on foot")),
    Rule("toothbrush", "Toothbrush and toothpaste", "Toiletries", _always("Every trip")),
    Rule("toiletries", "Toiletries (deodorant, shampoo)", "Toiletries", _always("Every trip")),
    Rule("medications", "Personal medications", "Health", _always("Every trip")),
    Rule("first_aid", "First-aid kit", "Health", _always("One for the group"), shared=True),
    Rule("phone_charger", "Phone charger", "Electronics", _always("Every trip")),
    Rule("power_bank", "Portable battery pack", "Electronics",
         _when(lambda ctx: ctx.visit_count > 0, lambda ctx: "Long days out with maps and photos")),
    Rule("id_wallet", "ID, wallet and cards", "Documents", _always("Every trip")),
    # Weather
    Rule("umbrella", "Umbrella", "Gear", _rain),
    Rule("rain_jacket", "Rain jacket", "Clothing", _rain),
    Rule("warm_layer", "Warm layer (sweater or fleece)", "Clothing", _low_below(COOL_F)),
    Rule("winter_coat", "Winter coat", "Clothing", _first(_snow, _low_below(FREEZING_F))),
    Rule("gloves", "Gloves", "Clothing", _first(_snow, _low_below(FREEZING_F))),
    Rule("beanie", "Warm hat", "Clothing", _first(_snow, _low_below(FREEZING_F))),
    Rule("thermals", "Thermal base layers", "Clothing", _low_below(BITTER_F)),
    Rule("snow_boots", "Waterproof boots", "Clothing", _snow),
    Rule("sunscreen", "Sunscreen", "Toiletries",
         _first(_high_above(HOT_F), _visiting("Sun at", "beach"), _snow), shared=True),
    Rule("sunglasses", "Sunglasses", "Gear", _first(_high_above(WARM_F), _visiting("Glare at", "beach"),
                                                    _when(lambda ctx: any(d.snowy for d in ctx.weather),
                                                          lambda ctx: "Glare off the snow"))),
    Rule("sun_hat", "Sun hat", "Clothing", _first(_high_above(VERY_HOT_F), _visiting("Shade at", "beach"))),
    Rule("water_bottle", "Reusable water bottle", "Gear",
         _first(_high_above(VERY_HOT_F), _visiting("Staying hydrated at", "nature", "adventure"))),
    # Places
    Rule("hiking_shoes", "Hiking shoes or boots", "Clothing", _visiting("Hiking at", "nature", types=HIKING_TYPES)),
    Rule("daypack", "Daypack", "Gear", _visiting("A day out at", "nature", "beach", "entertainment", "adventure")),
    Rule("bug_spray", "Bug spray", "Health", _visiting("Outdoors at", "nature"), shared=True),
    Rule("swimsuit", "Swimsuit", "Clothing", _visiting("Swimming at", "beach", "spa", types=SWIM_TYPES)),
    Rule("beach_towel", "Beach towel", "Gear", _visiting("Beach day at", "beach")),
    Rule("sandals", "Sandals or flip-flops", "Clothing", _visiting("Pool and beach days at", "beach", types=SWIM_TYPES)),
    Rule("ski_gear", "Ski goggles and ski socks", "Gear", _visiting("Skiing at", types=SKI_TYPES)),
    Rule("dressy_outfit", "One dressy outfit", "Clothing", _visiting("A night out at", "nightlife", "performing_arts")),
    Rule("modest_clothing", "Clothing that covers shoulders and knees", "Clothing",
         _visiting("Dress code at", "worship")),
    Rule("tote_bag", "Foldable tote bag", "Gear", _visiting("Shopping at", "market", "shopping")),
    # Getting there
    Rule("car_charger", "Car phone charger", "Electronics", _when(lambda ctx: ctx.is_road_trip, lambda ctx: "Road trip"),
         shared=True),
    Rule("phone_mount", "Phone mount for navigation", "Electronics",
         _when(lambda ctx: ctx.is_road_trip, lambda ctx: "Road trip"), shared=True),
    Rule("car_documents", "Driver's license, registration and insurance", "Documents",
         _when(lambda ctx: ctx.is_road_trip, lambda ctx: "Road trip"), shared=True),
    Rule("road_snacks", "Snacks and drinks for the car", "Misc",
         _when(lambda ctx: ctx.is_road_trip, lambda ctx: "Road trip"), shared=True),
    Rule("roadside_kit", "Roadside emergency kit (jumper cables, flashlight)", "Gear",
         _when(lambda ctx: ctx.is_road_trip, lambda ctx: "Road trip"), shared=True),
    Rule("cooler", "Cooler", "Gear",
         _when(lambda ctx: ctx.is_road_trip and ctx.days >= 3, lambda ctx: f"{ctx.days}-day road trip"), shared=True),
    Rule("travel_pillow", "Travel pillow", "Gear", _first(
        _when(lambda ctx: ctx.longest_drive_minutes >= LONG_DRIVE_MINUTES,
              lambda ctx: f"Drives up to {ctx.longest_drive_minutes / 60:.1f} hours"),
        _when(lambda ctx: ctx.has_flight, lambda ctx: "Flight"),
    )),
    Rule("headphones", "Headphones", "Electronics", _when(lambda ctx: ctx.has_flight, lambda ctx: "Flight")),
    Rule("passport", "Passport", "Documents", _when(
        lambda ctx: ctx.is_international,
        lambda ctx: "Stops outside the U.S. (" + ", ".join(sorted(c.upper() for c in ctx.countries if c != HOME_COUNTRY)) + ")",
    )),
    Rule("flight_id", "REAL ID for the airport", "Documents",
         _when(lambda ctx: ctx.has_flight and not ctx.is_international, lambda ctx: "Flight")),
    Rule("plug_adapter", "Plug adapter", "Electronics",
         _when(lambda ctx: ctx.is_international, lambda ctx: "Outlets may differ abroad")),
    Rule("travel_money", "Card with no foreign transaction fees", "Documents",
         _when(lambda ctx: ctx.is_international, lambda ctx: "Paying abroad")),
    # Length
    Rule("laundry", "Laundry bag and detergent pods", "Misc",
         _when(lambda ctx: ctx.days >= LONG_TRIP_DAYS, lambda ctx: f"{ctx.days}-day trip"), shared=True),
)


def suggest(ctx: PackingContext, rules: Iterable[Rule] = RULES) -> list[Suggestion]:
    """The items this trip needs, by category (in CATEGORIES order) and then rule order."""
    picked: list[Suggestion] = []
    for rule in rules:
        reason = rule.when(ctx)
        if not reason:
            continue
        picked.append(Suggestion(
            rule_key=rule.key,
            name=rule.name,
            category=rule.category,
            quantity=max(1, rule.quantity(ctx)),
            reason=reason,
            default_assignee=None if rule.shared else "everyone",
        ))
    order = {category: i for i, category in enumerate(CATEGORIES)}
    return sorted(picked, key=lambda s: order[s.category])  # stable: rule order within a category


# ---- reading a trip ----------------------------------------------------------------------------------------------


def _is_visit(activity_category: str, is_meal: bool, known: Optional[frozenset[str]]) -> bool:
    if is_meal or activity_category == "lodging":
        return False
    return known is None or activity_category in known


def build_context(
    trip: TripOut, plan: TripPlanResponse, known_categories: Optional[Iterable[str]] = None,
) -> PackingContext:
    """What the rules need from a trip and its plan. `known_categories` (the recommender's `config.categories`)
    leaves out placeholders like "Lunch on the road", as recommendation_system/trip_styles.py does."""
    known = frozenset(known_categories) if known_categories is not None else None
    days: list[Day] = sorted(plan.days, key=lambda d: d.day_index)

    categories: set[str] = set()
    place_types: set[str] = set()
    examples: dict[str, str] = {}
    visits = 0
    weather: list[DayConditions] = []
    for day in days:
        if day.weather is not None:
            w = day.weather
            weather.append(DayConditions(
                day_number=day.day_index + 1, max_temperature=w.max_temperature, min_temperature=w.min_temperature,
                precipitation_likelihood=w.precipitation_likelihood, condition=w.condition,
                is_historical_average=w.is_historical_average,
            ))
        for activity in day.activities:
            if not _is_visit(activity.category, activity.is_meal, known):
                continue
            visits += 1
            categories.add(activity.category)
            examples.setdefault(activity.category, activity.name)
            for place_type in {*activity.types, *([activity.primary_type] if activity.primary_type else [])}:
                place_types.add(place_type)
                examples.setdefault(place_type, activity.name)

    trip_days = len(days) if days else (trip.end_date - trip.start_date).days + 1
    has_flight = bool(trip.flight_route and trip.flight_route.has_flight) or any(leg.mode == "flight" for leg in plan.legs)
    return PackingContext(
        trip_type=trip.trip_type,
        days=max(trip_days, 1),
        weather=tuple(weather),
        categories=frozenset(categories),
        place_types=frozenset(place_types),
        example_places=examples,
        visit_count=visits,
        has_flight=has_flight,
        countries=frozenset(s.country_code.lower() for s in plan.stops if s.country_code),
        longest_drive_minutes=max((d.drive_minutes for d in days), default=0),
    )
