from datetime import date

import pytest

from recommendation_system import budget
from recommendation_system.domain import LatLng, Place, ResolvedStop, RouteLeg, SearchPool
from recommendation_system.places.parsing import fee
from recommendation_system.schemas import Activity, Day, TransportCost
from recommendation_system.tests.helpers import make_request, road_trip_request, stop

HERE = LatLng(41.39, 2.17)


def place(**fields) -> Place:
    return Place(id=fields.pop("id", "p"), name=fields.pop("name", "Somewhere"), location=HERE, **fields)


# --- What OpenStreetMap says ---

@pytest.mark.parametrize("raw, expected", [
    ({"fee": "no"}, False), ({"fee": "donation"}, False), ({"fee": "yes"}, True), ({"fee": "10 EUR"}, True),
    ({"fee": "yes @ (Su off)"}, True), ({}, None),
])
def test_osm_fee_tag(raw, expected):
    assert fee(raw) is expected


@pytest.mark.parametrize("charge, usd", [
    ("15 EUR", 15 * 1.08), ("€12", 12 * 1.08), ("12,50 EUR", 12.5 * 1.08), ("USD 20; children 10 USD", 20.0),
    ("£25", 25 * 1.27),
])
def test_charge_amounts_are_converted(config, charge, usd):
    assert budget.parse_charge(charge, config) == pytest.approx(usd)


@pytest.mark.parametrize("charge", ["15", "varies", "", None])
def test_charge_without_a_known_currency_is_ignored(config, charge):
    assert budget.parse_charge(charge, config) is None


# --- Activities ---

def test_osm_says_free(config):
    cost = budget.activity_cost(place(fee=False, primary_type="museum", country_code="es"), "museum", config)
    assert cost.usd == 0 and "Free" in cost.note


def test_listed_charge_wins_over_the_typical_price(config):
    cost = budget.activity_cost(place(charge="26 EUR", primary_type="church", country_code="es"), "worship", config)
    assert cost.usd == round(26 * 1.08) and "26 EUR" in cost.note


def test_museum_ticket_scales_with_local_prices(config):
    spain = budget.activity_cost(place(primary_type="museum", country_code="es"), "museum", config)
    swiss = budget.activity_cost(place(primary_type="museum", country_code="ch"), "museum", config)
    assert 0 < spain.usd < swiss.usd


def test_churches_are_free_unless_osm_says_they_charge(config):
    st_peters = budget.activity_cost(place(primary_type="church", notability=120, country_code="it"), "worship", config)
    sagrada = budget.activity_cost(place(primary_type="church", notability=109, fee=True, country_code="es"), "worship",
                                   config)
    assert st_peters.usd == 0 and sagrada.usd > 0


def test_famous_tickets_are_not_scaled_down_by_local_prices(config):
    rome = budget.activity_cost(place(primary_type="historical_landmark", notability=150, country_code="it"),
                                "landmark", config)
    us = budget.activity_cost(place(primary_type="historical_landmark", notability=150, country_code="us"),
                              "landmark", config)
    assert rome.usd == us.usd > 0


@pytest.mark.parametrize("summary", ["Triumphal arch in Rome", "Fountain in Rome, Italy", "Monumental column",
                                     "Public square in Madrid"])
def test_outdoor_monuments_are_free_however_famous(config, summary):
    cost = budget.activity_cost(place(primary_type="historical_landmark", notability=90, summary=summary,
                                      country_code="it"), "landmark", config)
    assert cost.usd == 0 and "free" in cost.note.lower()


def test_a_museum_typed_as_a_landmark_charges_like_one(config):
    cost = budget.activity_cost(place(primary_type="tourist_attraction", summary="History museum in Dallas, Texas",
                                      country_code="us"), "landmark", config)
    assert cost.usd > 0 and "museum" in cost.note


def test_place_named_in_the_description_does_not_count(config):
    """'Basilica in Plaza Mayor' is a basilica, not a plaza: only the part before 'in' says what it is."""
    cost = budget.activity_cost(place(primary_type="museum", summary="Art museum in the Plaza Mayor",
                                      country_code="es"), "museum", config)
    assert cost.usd > 0


def test_usually_free_place_tagged_fee_yes_costs_something(config):
    assert budget.activity_cost(place(primary_type="park", fee=True, country_code="us"), "park", config).usd > 0


def test_type_price_beats_category(config):
    zoo = budget.activity_cost(place(primary_type="zoo", country_code="us"), "family", config)
    garden = budget.activity_cost(place(primary_type="botanical_garden", country_code="us"), "park", config)
    assert zoo.usd == 35 and garden.usd == 10


# --- Meals ---

@pytest.mark.parametrize("start, kind", [("07:30", "breakfast"), ("12:00", "lunch"), ("15:30", "lunch"),
                                         ("19:00", "dinner")])
def test_meal_kind_from_start_time(start, kind):
    assert budget.meal_kind_at(start) == kind


def test_dinner_costs_more_than_breakfast_and_steak_more_than_noodles(config):
    spot = place(primary_type="restaurant", country_code="us")
    assert budget.meal_cost(spot, "dinner", None, config).usd > budget.meal_cost(spot, "breakfast", None, config).usd
    steak = place(primary_type="steak_house", types=("steak_house", "restaurant"), country_code="us")
    noodles = place(primary_type="noodle_restaurant", types=("noodle_restaurant", "restaurant"), country_code="us")
    assert budget.meal_cost(steak, "dinner", None, config).usd > budget.meal_cost(noodles, "dinner", None, config).usd


def test_famous_restaurant_costs_more_and_chain_less(config):
    plain = budget.meal_cost(place(primary_type="restaurant", country_code="us"), "lunch", None, config).usd
    famous = budget.meal_cost(place(primary_type="restaurant", wikidata="Q1", notability=8, country_code="us"),
                              "lunch", None, config).usd
    chain = budget.meal_cost(place(primary_type="restaurant", brand="Chain", country_code="us"), "lunch", None,
                             config).usd
    assert chain < plain < famous


def test_placeholder_meal_is_priced_in_the_trips_country(config):
    us = budget.meal_cost(None, "lunch", "us", config)
    vn = budget.meal_cost(None, "lunch", "vn", config)
    assert 0 < vn.usd < us.usd


# --- Getting there ---

def _stop(lat: float, lng: float, name: str) -> ResolvedStop:
    return ResolvedStop(index=0, query=name, name=name, place_id="x", location=LatLng(lat, lng), radius_km=5,
                        country_code="es")


def test_flight_from_far_away(config):
    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    cost = budget.transport_cost(make_request(departure=stop("Chicago")), pool, _stop(41.88, -87.63, "Chicago"), config)
    assert cost.kind == "flight" and 900 <= cost.usd <= 1100 and cost.origin == "Chicago"


def test_close_departure_is_ground_travel(config):
    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    girona = _stop(41.98, 2.82, "Girona")
    cost = budget.transport_cost(make_request(), pool, girona, config)
    assert cost.kind == "ground" and 0 < cost.usd < 100


def test_no_departure_leaves_the_flight_out_and_says_so(config):
    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    cost = budget.transport_cost(make_request(), pool, None, config)
    assert cost.kind == "none" and cost.usd == 0 and "departure" in cost.note


def test_disabled_suggest_transport_leaves_flight_out(config):
    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    chicago = _stop(41.88, -87.63, "Chicago")
    req = make_request(suggest_transport=False)
    cost = budget.transport_cost(req, pool, chicago, config)
    assert cost.kind == "none" and cost.usd == 0 and "disabled" in cost.note.lower()


def test_a_trip_without_travel_suggestions_still_has_its_flight_estimated(config):
    """For someone viewing the trip shared: what getting there would cost, though the trip itself leaves it out."""
    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    chicago = _stop(41.88, -87.63, "Chicago")
    estimate = budget.transport_estimate(make_request(suggest_transport=False), pool, chicago, config)
    assert estimate is not None and estimate.kind == "flight" and 900 <= estimate.usd <= 1100
    # With suggestions on, the trip's own transport already has it.
    assert budget.transport_estimate(make_request(), pool, chicago, config) is None


def test_lodging_is_estimated_for_every_night_at_the_destinations_price_level(config):
    from recommendation_system.schemas import BudgetSummary, Day, TransportCost

    pool = SearchPool(stops=[_stop(41.39, 2.17, "Barcelona")], legs=[], candidates=[])
    per_night = budget.lodging_per_night(pool, config)
    assert per_night == round(config.budget.lodging_per_night_usd * config.budget.index_of("es") / 5) * 5
    days = [Day(date=f"2026-06-0{i}", day_index=i - 1, kind="explore", stop_name="Barcelona") for i in range(1, 5)]
    summary = budget.with_estimates(BudgetSummary(transport=TransportCost(kind="none")), None, per_night, days)
    assert summary.lodging_estimate_usd == per_night * 3  # four days, three nights


def test_road_trip_pays_fuel_for_every_km(config):
    pool = SearchPool(stops=[_stop(32.8, -96.8, "Dallas"), _stop(37.3, -107.9, "Durango")],
                      legs=[RouteLeg(distance_km=1100, duration_min=660)], candidates=[])
    cost = budget.transport_cost(road_trip_request(), pool, None, config)
    assert cost.kind == "fuel" and cost.usd == round(1100 * config.budget.fuel_usd_per_km, -1)
    assert budget.local_transit_per_day(road_trip_request(), pool, config) == 0


# --- Adding it up ---

def _day(costs: list[tuple[float, bool]]) -> Day:
    acts = [Activity(place_id=f"p{i}", name=f"P{i}", category="meal" if meal else "museum", start_time="09:00",
                     end_time="10:00", is_meal=meal, estimated_cost_usd=usd) for i, (usd, meal) in enumerate(costs)]
    return Day(date=date(2026, 11, 2), day_index=0, kind="explore", stop_name="X", activities=acts)


def test_summary_adds_up_and_reports_within(config):
    flight = TransportCost(kind="flight", usd=1000)
    summary = budget.summarize([_day([(20, False), (15, True), (30, True)])], flight, 2000, 10)
    assert summary.total_usd == 1000 + 20 + 45 + 10
    assert (summary.activities_usd, summary.meals_usd, summary.local_transit_usd) == (20, 45, 10)
    assert summary.status == "within" and summary.remaining_usd == 2000 - 1075
    # Without a lodging figure (a plan priced before lodging was counted), the message says it's left out.
    assert not summary.lodging_included and summary.lodging_usd is None
    assert "places to stay aren't in this estimate" in summary.message.lower()


def test_summary_over_budget_says_what_the_trip_needs(config):
    flight = TransportCost(kind="flight", usd=1000)
    summary = budget.summarize([_day([(20, False)])], flight, 800, 0, cheapest_plan_usd=1010)
    assert summary.status == "over" and summary.remaining_usd < 0
    assert "$1,010" in summary.message and "getting there alone" in summary.message


def test_summary_without_a_budget(config):
    summary = budget.summarize([_day([(20, False)])], TransportCost(kind="none"), None, 0)
    assert summary.status == "no_budget" and summary.remaining_usd is None


def test_a_destination_trips_side_trips_are_in_its_transport_cost(config):
    from recommendation_system.budget.transport import side_trip_cost
    from recommendation_system.domain import LatLng, ResolvedStop, RouteLeg, SearchPool
    from recommendation_system.tests.helpers import make_request, stop

    stops = [ResolvedStop(index=i, query=n, name=n, place_id=n, location=LatLng(40 + i, 2), radius_km=5)
             for i, n in enumerate(["Paris", "Nice", "Rome"])]
    one = make_request(stops=[stop("Barcelona"), stop("Paris")])
    pool1 = SearchPool(stops=stops[:2], legs=[RouteLeg(700, 60), RouteLeg(700, 60)], candidates=[])
    usd, what = side_trip_cost(one, pool1, config)
    assert usd > 0 and "round-trip" in what  # one extra: one round-trip fare

    two = make_request(stops=[stop("Barcelona"), stop("Paris"), stop("Madrid")])
    pool2 = SearchPool(stops=stops, legs=[RouteLeg(700, 60)] * 3, candidates=[])
    chained, what2 = side_trip_cost(two, pool2, config)
    assert chained > usd and "one-way" in what2  # three one-way hops cost more than one round trip

    driven = two.model_copy(update={"additional_mode": "road"})
    fuel, what3 = side_trip_cost(driven, pool2, config)
    assert fuel == pytest.approx(round(2100 * config.budget.fuel_usd_per_km / 10) * 10) and "fuel" in what3
    assert side_trip_cost(make_request(), SearchPool(stops=stops[:1], legs=[], candidates=[]), config) == (0.0, "")


def test_side_trips_add_to_the_main_flights_cost_and_are_named_in_its_note(config):
    from recommendation_system.budget.transport import transport_cost
    from recommendation_system.tests.helpers import make_request, stop

    stops = [ResolvedStop(index=i, query=n, name=n, place_id=n, location=LatLng(40 + i * 3, 2 + i), radius_km=5)
             for i, n in enumerate(["Paris", "Nice"])]
    pool = SearchPool(stops=stops, legs=[RouteLeg(700, 60)] * 2, candidates=[])
    departure = ResolvedStop(index=-1, query="NYC", name="New York", place_id="nyc", location=LatLng(40.7, -74.0), radius_km=5)
    request = make_request(stops=[stop("Paris"), stop("Nice")])
    with_extra = transport_cost(request, pool, departure, config)
    alone = transport_cost(make_request(stops=[stop("Paris")]), SearchPool(stops=stops[:1], legs=[], candidates=[]),
                           departure, config)
    assert with_extra.usd > alone.usd and "plus a round-trip flight" in with_extra.note
