"""The packing list's suggestion rules (app/services/packing_rules.py): pure, no Firestore or network."""

from __future__ import annotations

from datetime import date, datetime, timezone

from app.schemas.flights import FlightRouteResponse
from app.schemas.trips import TripMember, TripOut, TripPreferencesOut
from app.services.packing_rules import (
    CATEGORIES,
    MAX_DAILY_CLOTHES,
    RULES,
    DayConditions,
    PackingContext,
    build_context,
    suggest,
)
from recommendation_system.schemas import Activity, Day, DayWeather, LatLngOut, LegOut, StopOut, TripPlanResponse

T0 = datetime(2026, 7, 1, tzinfo=timezone.utc)


def keys(ctx: PackingContext) -> set[str]:
    return {s.rule_key for s in suggest(ctx)}


def by_key(ctx: PackingContext) -> dict[str, object]:
    return {s.rule_key: s for s in suggest(ctx)}


def mild(day_number: int = 1) -> DayConditions:
    return DayConditions(day_number=day_number, max_temperature=70, min_temperature=58, precipitation_likelihood=10,
                         condition="Partly Cloudy")


# ---- the rules ---------------------------------------------------------------------------------------------------


def test_every_trip_gets_the_basics() -> None:
    got = keys(PackingContext(days=1))
    assert {"toothbrush", "phone_charger", "id_wallet", "underwear", "socks", "medications"} <= got
    assert "sleepwear" not in got  # a day trip has no night away


def test_rain_suggests_an_umbrella_and_says_which_day() -> None:
    ctx = PackingContext(days=3, weather=(mild(1), DayConditions(day_number=2, precipitation_likelihood=70,
                                                                 condition="Light Rain"), mild(3)))
    got = by_key(ctx)
    assert "umbrella" in got and "rain_jacket" in got
    assert got["umbrella"].reason == "Rain likely on Day 2 (70% chance)"
    assert got["umbrella"].category == "Gear"


def test_a_high_chance_of_rain_counts_without_a_rain_condition() -> None:
    assert "umbrella" in keys(PackingContext(weather=(DayConditions(day_number=1, precipitation_likelihood=55),)))
    assert "umbrella" not in keys(PackingContext(weather=(mild(),)))


def test_snow_suggests_winter_gear_not_an_umbrella() -> None:
    ctx = PackingContext(weather=(DayConditions(day_number=1, max_temperature=30, min_temperature=20,
                                                precipitation_likelihood=80, condition="Snow Showers"),))
    got = keys(ctx)
    assert {"winter_coat", "gloves", "beanie", "snow_boots", "thermals", "sunglasses"} <= got
    assert "umbrella" not in got  # "Snow Showers" is snow, not rain


def test_cool_nights_suggest_a_warm_layer_only() -> None:
    got = keys(PackingContext(weather=(DayConditions(day_number=1, max_temperature=68, min_temperature=48),)))
    assert "warm_layer" in got
    assert "winter_coat" not in got


def test_heat_suggests_sun_protection() -> None:
    got = by_key(PackingContext(weather=(DayConditions(day_number=1, max_temperature=91, min_temperature=74),)))
    assert {"sunscreen", "sunglasses", "sun_hat", "water_bottle"} <= set(got)
    assert got["sunscreen"].default_assignee is None  # one bottle for the group
    assert got["sunglasses"].default_assignee == "everyone"


def test_seasonal_estimates_still_count_and_say_so() -> None:
    far_off = DayConditions(day_number=1, max_temperature=40, min_temperature=28, condition="Snow Showers",
                            is_historical_average=True)
    got = by_key(PackingContext(weather=(far_off,)))
    assert "winter_coat" in got
    assert got["winter_coat"].reason.endswith("(typical for the season)")


def test_a_hike_suggests_hiking_shoes_and_names_the_place() -> None:
    ctx = PackingContext(categories=frozenset({"nature"}), place_types=frozenset({"hiking_area"}),
                         example_places={"hiking_area": "Bear Lake Trail", "nature": "Bear Lake Trail"}, visit_count=4)
    got = by_key(ctx)
    assert {"hiking_shoes", "walking_shoes", "daypack", "bug_spray"} <= set(got)
    assert got["hiking_shoes"].reason == "Hiking at Bear Lake Trail"


def test_beach_and_nightlife() -> None:
    got = keys(PackingContext(categories=frozenset({"beach", "nightlife"}), visit_count=2))
    assert {"swimsuit", "beach_towel", "sandals", "sunscreen", "dressy_outfit"} <= got


def test_a_road_trip_suggests_car_things_for_the_group() -> None:
    got = by_key(PackingContext(trip_type="road_trip", days=4, longest_drive_minutes=300))
    assert {"car_charger", "phone_mount", "car_documents", "road_snacks", "roadside_kit", "cooler", "travel_pillow"} <= set(got)
    assert got["car_charger"].default_assignee is None
    assert "car_charger" not in keys(PackingContext(trip_type="destination"))


def test_flights_and_other_countries() -> None:
    domestic = keys(PackingContext(has_flight=True, countries=frozenset({"us"})))
    assert {"flight_id", "headphones", "travel_pillow"} <= domestic
    assert "passport" not in domestic and "plug_adapter" not in domestic

    abroad = by_key(PackingContext(has_flight=True, countries=frozenset({"us", "fr"})))
    assert {"passport", "plug_adapter", "travel_money"} <= set(abroad)
    assert "flight_id" not in abroad
    assert abroad["passport"].reason == "Stops outside the U.S. (FR)"


def test_quantities_scale_with_the_trip_and_are_capped() -> None:
    assert by_key(PackingContext(days=3))["underwear"].quantity == 3
    long_trip = by_key(PackingContext(days=14))
    assert long_trip["socks"].quantity == MAX_DAILY_CLOTHES
    assert "laundry" in long_trip
    assert long_trip["shirts"].quantity == 7
    assert long_trip["pants"].quantity == 4
    assert "laundry" not in keys(PackingContext(days=3))


def test_output_is_deterministic_grouped_by_category_and_without_duplicates() -> None:
    ctx = PackingContext(trip_type="road_trip", days=5, weather=(mild(1), DayConditions(day_number=2, condition="Rain")),
                         categories=frozenset({"beach", "nature"}), visit_count=6, has_flight=True)
    first, second = suggest(ctx), suggest(ctx)
    assert first == second
    rule_keys = [s.rule_key for s in first]
    assert len(rule_keys) == len(set(rule_keys))
    positions = [CATEGORIES.index(s.category) for s in first]
    assert positions == sorted(positions)


def test_rule_keys_are_unique() -> None:
    all_keys = [rule.key for rule in RULES]
    assert len(all_keys) == len(set(all_keys))


# ---- reading a trip ----------------------------------------------------------------------------------------------


def _trip(**overrides: object) -> TripOut:
    fields: dict[str, object] = dict(
        id="t1", name="Colorado", trip_type="road_trip", start_date=date(2026, 7, 1), end_date=date(2026, 7, 3),
        is_round_trip=False, visibility="private", destination_summary="Denver → Estes Park",
        preferences=TripPreferencesOut(), trip_members={"me": TripMember(role="owner", joined_at=T0)},
        created_at=T0, updated_at=T0,
    )
    fields.update(overrides)
    return TripOut(**fields)  # type: ignore[arg-type]


def _activity(name: str, category: str, *, types: list[str] | None = None, is_meal: bool = False) -> Activity:
    return Activity(name=name, category=category, start_time="10:00", end_time="11:00", is_meal=is_meal,
                    types=types or [])


def test_build_context_reads_weather_places_and_drives_from_the_plan() -> None:
    plan = TripPlanResponse(
        trip_id="t1",
        days=[
            Day(date=date(2026, 7, 2), day_index=1, kind="explore", stop_name="Estes Park", activities=[
                _activity("Bear Lake Trail", "nature", types=["hiking_area"]),
                _activity("Lunch on the road", "lunch"),  # a placeholder, not a known category
                _activity("Cafe Dinner", "restaurant", is_meal=True),
            ], weather=DayWeather(max_temperature=72, min_temperature=45, precipitation_likelihood=60,
                                  condition="Showers")),
            Day(date=date(2026, 7, 1), day_index=0, kind="transit", stop_name="Denver", drive_minutes=95),
        ],
        stops=[StopOut(index=0, query="Denver", name="Denver", location=LatLngOut(lat=39.7, lng=-105.0),
                       radius_km=10, country_code="US")],
        legs=[LegOut(index=0, from_stop=0, to_stop=1, distance_km=100, duration_min=95, transit_days=0)],
    )
    ctx = build_context(_trip(), plan, known_categories={"nature", "restaurant"})
    assert ctx.days == 2
    assert ctx.trip_type == "road_trip"
    assert ctx.visit_count == 1
    assert ctx.categories == {"nature"}
    assert ctx.example_places["hiking_area"] == "Bear Lake Trail"
    assert ctx.weather == (DayConditions(day_number=2, max_temperature=72, min_temperature=45,
                                         precipitation_likelihood=60, condition="Showers"),)
    assert ctx.longest_drive_minutes == 95
    assert ctx.countries == {"us"} and not ctx.is_international
    assert not ctx.has_flight

    got = keys(ctx)
    assert {"umbrella", "hiking_shoes", "warm_layer", "car_charger"} <= got


def test_build_context_without_a_plan_uses_the_trip_dates_and_spots_flights() -> None:
    trip = _trip(trip_type="destination", flight_route=FlightRouteResponse(has_flight=True))
    ctx = build_context(trip, TripPlanResponse(trip_id="t1"))
    assert ctx.days == 3
    assert ctx.has_flight
    plan = TripPlanResponse(trip_id="t1", legs=[LegOut(index=0, from_stop=0, to_stop=1, distance_km=900,
                                                       duration_min=120, transit_days=1, mode="flight")])
    assert build_context(_trip(trip_type="destination"), plan).has_flight
