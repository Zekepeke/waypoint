"""What a place costs one traveler, estimated from open data.

No open source publishes prices, so a cost is, in order:
1. what OpenStreetMap says: fee=no (free, or by donation), or a charge tag with an amount ("15 EUR");
2. else a typical price for its kind of place (budget.type_prices, then budget.activity_prices), with a higher
   one for famous places (the Sagrada Familia charges, a neighborhood church doesn't), or budget.paid_price when
   OSM says fee=yes for a kind of place that's usually free;
3. scaled by the country's price level (budget.price_index).
Meals: the meal's typical price, scaled by what the spot is (a steakhouse costs more than a noodle bar), whether
it's famous or a chain, and the price level.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Literal, Optional

from recommendation_system.config import RecommenderConfig
from recommendation_system.domain import Place

MealKind = Literal["breakfast", "lunch", "dinner"]

_AMOUNT = re.compile(r"(\d+(?:[.,]\d{1,2})?)")
_CODE = re.compile(r"\b([A-Za-z]{3})\b")


@dataclass(frozen=True)
class Cost:
    usd: float
    note: str


def _round(usd: float) -> float:
    """Whole dollars: these are estimates, cents would claim a precision they don't have."""
    return float(round(usd))


def parse_charge(charge: Optional[str], config: RecommenderConfig) -> Optional[float]:
    """The first amount in an OSM charge tag, in USD: "15 EUR", "€15", "12.50 USD; children 6 USD". None when
    there's no amount or no currency we know (a bare "15" could be any currency)."""
    if not charge:
        return None
    b = config.budget
    amount = _AMOUNT.search(charge)
    if amount is None:
        return None
    currency = next((code for symbol, code in b.currency_symbols.items() if symbol in charge), None)
    if currency is None:
        currency = next((m.lower() for m in _CODE.findall(charge) if m.lower() in b.usd_per_currency), None)
    if currency is None:
        return None
    return float(amount.group(1).replace(",", ".")) * b.usd_per_currency[currency]


def _described_as(place: Place, kinds: list[str]) -> Optional[str]:
    """The first of `kinds` the place's one-line description names, as a whole word ("triumphal arch in Rome")."""
    if not place.summary:
        return None
    # Only the part saying what it is, not where: "basilica in Rome" shouldn't match a "Rome" kind.
    what = re.split(r"\b(?:in|on|at|near|of)\b", place.summary.lower(), maxsplit=1)[0]
    return next((k for k in kinds if re.search(rf"\b{re.escape(k)}s?\b", what)), None)


def activity_cost(place: Place, category: str, config: RecommenderConfig) -> Cost:
    """Entry for one traveler."""
    b = config.budget
    if place.fee is False:
        return Cost(0.0, "Free entry")
    listed = parse_charge(place.charge, config)
    if listed is not None:
        return Cost(_round(listed), f"Listed price: {place.charge}")
    index = b.index_of(place.country_code)
    if place.fee is not True:
        if (kind := _described_as(place, b.free_kinds)) is not None:
            return Cost(0.0, f"Usually free to see (a {kind})")
        if (kind := _described_as(place, list(b.paid_kinds))) is not None:
            return Cost(_round(b.paid_kinds[kind] * index), f"Typical {kind} entry, at local prices")
    rule = (b.type_prices.get(place.primary_type or "") or b.activity_prices.get(category)
            or b.activity_prices["other"])
    famous = place.notability >= b.famous_notability and rule.famous_price is not None
    label = config.categories[category].label.lower() if category in config.categories else "visit"
    if famous and rule.famous_price is not None:
        # Headline sights charge headline prices wherever they are: not scaled down by the price level.
        return Cost(_round(rule.famous_price), f"Typical ticket for a famous {label}")
    base = rule.price
    if base == 0 and place.fee is True:
        base = b.paid_price
    usd = _round(base * index)
    if usd <= 0:
        return Cost(0.0, "Usually free to visit")
    return Cost(usd, f"Typical {label} entry, at local prices")


def meal_kind_at(start_time: str) -> MealKind:
    """Which meal a visit starting at "HH:MM" is."""
    hour = int(start_time.split(":")[0]) if start_time else 12
    return "breakfast" if hour < 11 else "lunch" if hour < 16 else "dinner"


def typical_meal_kind(place: Place, config: RecommenderConfig) -> MealKind:
    """The meal a spot is usually planned for: breakfast at cafes and bakeries, dinner at restaurants."""
    breakfast_only = set(config.meals.breakfast.categories) - set(config.meals.dinner.categories)
    cafe_types = {t for c in breakfast_only for t in config.categories[c].types}
    return "breakfast" if place.primary_type in cafe_types else "dinner"


def meal_cost(place: Optional[Place], kind: MealKind, country_code: Optional[str],
              config: RecommenderConfig) -> Cost:
    """One traveler's meal at this spot (None: a placeholder meal, e.g. lunch on the road)."""
    b = config.budget
    index = b.index_of(place.country_code if place is not None and place.country_code else country_code)
    base = b.meal_prices[kind] * index
    if place is None:
        return Cost(_round(base * b.placeholder_meal_multiplier), f"Typical {kind}, at local prices")
    if place.charge and (listed := parse_charge(place.charge, config)) is not None:
        return Cost(_round(listed), f"Listed price: {place.charge}")
    types = [place.primary_type, *place.types] if place.primary_type else list(place.types)
    kind_of = next((t for t in types if t in b.meal_type_multipliers), None)
    multiplier = b.meal_type_multipliers[kind_of] if kind_of else 1.0
    notes = []
    if kind_of and multiplier != 1.0:
        notes.append(kind_of.replace("_", " "))
    if place.wikidata and place.notability >= 3:
        multiplier *= b.famous_meal_multiplier
        notes.append("well known")
    elif place.brand:
        multiplier *= b.chain_meal_multiplier
        notes.append("chain")
    detail = f" ({', '.join(notes)})" if notes else ""
    return Cost(_round(base * multiplier), f"Typical {kind}{detail}, at local prices")


def place_cost(place: Place, category: str, config: RecommenderConfig, kind: Optional[MealKind] = None) -> Cost:
    """A place's cost to one traveler: entry, or for a meal spot a meal there (its typical meal unless given)."""
    if category in set(config.meals.categories):
        return meal_cost(place, kind or typical_meal_kind(place, config), place.country_code, config)
    return activity_cost(place, category, config)


def to_usd(amount: float, currency: Optional[str], config: Optional[RecommenderConfig] = None) -> Optional[float]:
    """An amount in another currency in USD, at budget.usd_per_currency's rates (static: close enough for an
    estimate). None for a currency the table doesn't have, so a price in it isn't mistaken for dollars."""
    code = (currency or "USD").strip().lower()
    if code == "usd":
        return round(float(amount), 2)
    if config is None:
        from recommendation_system.config import get_recommender_config

        config = get_recommender_config()
    rate = config.budget.usd_per_currency.get(code)
    return round(float(amount) * rate, 2) if rate else None
