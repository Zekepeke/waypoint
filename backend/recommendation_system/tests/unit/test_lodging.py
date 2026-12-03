"""Places to stay per traveler (Story S3-6): a room's price split among the people sharing it, the trip's real hotel
prices and fares in place of estimates, and current_budget pricing the plan with what the trip has picked."""

from datetime import date

import pytest

from recommendation_system import budget
from recommendation_system.api.service import current_budget
from recommendation_system.budget.lodging import LiveCosts, lodging_for, side_trips_with_fares
from recommendation_system.budget.pricing import to_usd
from recommendation_system.schemas import Activity, Day, TransportCost


def test_a_room_is_split_among_the_people_sharing_it():
    # 3 travelers in 2 rooms ($100 a night, 4 nights): every room for the stay, over everyone.
    lodging = lodging_for(100, 4, travelers=3, rooms=2)
    assert lodging is not None
    assert lodging.room_stay_usd == 400 and lodging.group_usd == 800
    assert lodging.per_traveler_usd == pytest.approx(800 / 3, abs=0.01)
    assert not lodging.included


def test_a_solo_traveler_pays_the_whole_room():
    lodging = lodging_for(150, 3, travelers=1, rooms=1)
    assert lodging is not None and lodging.per_traveler_usd == 450


def test_rooms_are_kept_between_one_and_one_each():
    assert lodging_for(100, 2, travelers=2, rooms=5).group_usd == 400  # can't have more rooms than people
    assert lodging_for(100, 2, travelers=0, rooms=0).group_usd == 200  # at least one of each


def test_the_trips_hotel_price_replaces_the_estimate():
    lodging = lodging_for(100, 4, travelers=2, rooms=1, room_stay_usd=640)
    assert lodging.included and lodging.room_stay_usd == 640 and lodging.per_traveler_usd == 320


def test_nights_without_a_hotel_price_are_estimated():
    # Two stays priced at $500 together, two more nights unpriced at the $90 estimate.
    lodging = lodging_for(90, 6, travelers=2, rooms=1, room_stay_usd=500, unpriced_nights=2)
    assert lodging.room_stay_usd == 680 and not lodging.included


def test_no_lodging_without_an_estimate_or_nights():
    assert lodging_for(None, 3, 2, 1) is None
    assert lodging_for(100, 0, 2, 1) is None


def test_side_trips_use_real_fares_where_legs_have_them():
    assert side_trips_with_fares(600, []) == 600
    assert side_trips_with_fares(600, [None, None]) == 600
    assert side_trips_with_fares(600, [250, None]) == 250 + 300  # the unpriced leg keeps its share of the estimate
    assert side_trips_with_fares(600, [250, 180]) == 430


def test_prices_in_other_currencies_are_converted_or_dropped(config):
    assert to_usd(100, "USD", config) == 100
    assert to_usd(100, "eur", config) == pytest.approx(100 * config.budget.usd_per_currency["eur"])
    assert to_usd(100, "XYZ", config) is None  # never taken for dollars
    assert to_usd(42, None, config) == 42


def _day(i: int, usd: float) -> Day:
    return Day(date=date(2026, 6, 1 + i), day_index=i, kind="explore", stop_name="Lisbon",
               activities=[Activity(place_id=f"p{i}", name=f"P{i}", category="museum", start_time="10:00",
                                    end_time="11:00", estimated_cost_usd=usd)])


def test_the_summary_counts_each_travelers_share_of_a_room(config):
    lodging = lodging_for(120, 3, travelers=4, rooms=2)
    summary = budget.summarize([_day(0, 20)], TransportCost(kind="flight", usd=500), 2000, 10,
                               lodging=lodging, travelers=4, rooms=2)
    assert summary.lodging_usd == 180  # $120 x 3 nights x 2 rooms / 4 travelers
    assert summary.total_usd == 500 + 20 + 10 + 180
    assert (summary.travelers, summary.rooms, summary.lodging_group_usd) == (4, 2, 720)
    assert "per traveler" in summary.message and "aren't in this estimate" not in summary.message


def _latest(transport: TransportCost, travelers: int = 1, rooms: int = 1) -> dict:
    stored = budget.summarize([_day(i, 20) for i in range(4)], transport, 3000, 10,
                              lodging=lodging_for(100, 3, travelers, rooms), travelers=travelers, rooms=rooms)
    stored = stored.model_copy(update={"lodging_per_night_usd": 100})
    return {"budget": stored.model_dump(by_alias=True, mode="json"), "transitPerDayUsd": 10.0}


def test_current_budget_prices_the_plan_with_the_trips_picks():
    days = [_day(i, 20) for i in range(4)]  # 4 days, 3 nights
    latest = _latest(TransportCost(kind="flight", usd=900, side_trips_usd=300))
    plain = current_budget(latest, days)
    assert plain is not None and plain.lodging_usd == 300 and plain.travelers == 1

    live = LiveCosts(travelers=3, rooms=2, home_fare_usd=480, side_fares_usd=[120, None], room_stay_usd=450)
    now = current_budget(latest, days, live)
    assert now is not None
    assert now.transport.usd == 480 + 120 + 150  # the fare there and back, a leg's fare and the other's estimate
    assert now.transport.side_trips_estimate_usd == 300  # kept to price another fare against later
    assert now.lodging_included and now.lodging_group_usd == 900 and now.lodging_usd == 300
    assert (now.travelers, now.rooms) == (3, 2)
    assert now.total_usd == pytest.approx(now.transport.usd + 80 + 40 + 300)


def test_an_estimated_room_is_shared_when_people_join():
    days = [_day(i, 20) for i in range(4)]
    latest = _latest(TransportCost(kind="flight", usd=600))
    now = current_budget(latest, days, LiveCosts(travelers=2, rooms=1))
    assert now.lodging_usd == 150 and not now.lodging_included  # $100 x 3 nights, two in the room
    assert now.lodging_estimate_usd == 150


def test_a_trip_without_suggested_travel_keeps_its_transport():
    days = [_day(i, 20) for i in range(4)]
    latest = _latest(TransportCost(kind="none", note="Travel suggestions disabled for this trip."))
    now = current_budget(latest, days, LiveCosts(home_fare_usd=500))
    assert now.transport.kind == "none" and now.transport.usd == 0


def test_the_cheapest_plan_moves_with_the_rooms():
    # Generated for 4 in 2 rooms with a cheapest plan of $700; then they take 1 room each: lodging per traveler
    # doubles, and so does what the cheapest version would need.
    days = [_day(i, 20) for i in range(4)]
    stored = budget.summarize(days, TransportCost(kind="flight", usd=500), 650, 10, cheapest_plan_usd=700,
                              lodging=lodging_for(100, 3, 4, 2), travelers=4, rooms=2)
    latest = {"budget": stored.model_copy(update={"lodging_per_night_usd": 100}).model_dump(by_alias=True, mode="json"),
              "transitPerDayUsd": 10.0}
    now = current_budget(latest, days, LiveCosts(travelers=4, rooms=4))
    assert now.lodging_usd == 300 and stored.lodging_usd == 150
    assert now.cheapest_plan_usd == 700 + 150


def test_a_fitted_plan_over_because_of_its_room_says_so():
    lodging = lodging_for(200, 3, 4, 4)
    summary = budget.summarize([_day(0, 20)], TransportCost(kind="flight", usd=500), 900, 10, fitted=True,
                               lodging=lodging, travelers=4, rooms=4)
    assert summary.status == "over" and "sharing rooms or a cheaper hotel" in summary.message
    assert "Swap a few paid stops" not in summary.message
