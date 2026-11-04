import pytest

from app.errors import TripTooShort
from recommendation_system.domain import RouteLeg
from recommendation_system.scheduling.hub_trip import hub_blocks, travel_days_for


def days_at(blocks, stop):
    return sum(b.days for b in blocks if b.kind == "stay" and b.stop == stop)


def order(blocks):
    return [(b.kind, b.stop) for b in blocks]


def test_one_extra_destination_is_a_side_trip_from_the_hub_then_the_day_home():
    blocks = hub_blocks(8, 1, [0, 0])
    assert order(blocks) == [("stay", 0), ("stay", 1), ("depart", 0)]  # the hub, the side trip, the way home
    assert sum(b.days for b in blocks) == 8
    assert days_at(blocks, 0) > days_at(blocks, 1) >= 1
    # the last day is only the way home: back from the side trip to the hub, and the flight home from there
    assert blocks[-1].days == 1 and blocks[-1].leg == 1


def test_the_hub_has_the_most_days_and_every_extra_gets_a_day():
    for total in range(5, 25):
        blocks = hub_blocks(total, 3, [0, 0, 0, 0])
        assert sum(b.days for b in blocks) == total
        extras = [days_at(blocks, i) for i in (1, 2, 3)]
        assert all(d >= 1 for d in extras)
        assert days_at(blocks, 0) >= 1 and blocks[-1].kind == "depart"  # the hub's days, and the day home
        assert max(extras) <= max(1, int(days_at(blocks, 0) * 2 / 3 + 1e-9)), (total, extras)  # never over 2/3 of the hub


def test_several_extras_are_chained_in_order_after_the_hub_and_end_on_the_day_home():
    blocks = hub_blocks(12, 3, [0, 0, 0, 0])
    assert order(blocks) == [("stay", 0), ("stay", 1), ("stay", 2), ("stay", 3), ("depart", 0)]


def test_a_trip_too_short_to_give_every_place_a_day_is_refused():
    with pytest.raises(TripTooShort):
        hub_blocks(3, 2, [0, 0, 0])  # a day at the hub, one in each of two extras and the day home is 4
    assert sum(b.days for b in hub_blocks(4, 2, [0, 0, 0])) == 4  # exactly enough


def test_driven_side_trips_spend_days_on_the_road_before_the_days_at_each_place():
    blocks = hub_blocks(10, 1, [1, 1])  # a day's drive each way
    assert order(blocks) == [("stay", 0), ("travel", 1), ("stay", 1), ("travel", 0), ("depart", 0)]
    assert sum(b.days for b in blocks) == 10
    assert days_at(blocks, 1) >= 1 and days_at(blocks, 0) >= 1
    assert blocks[-1].leg is None  # the drive back took its own day: the day home is only the flight
    with pytest.raises(TripTooShort):
        hub_blocks(4, 1, [1, 1])  # 2 + 1 + 2 driving days


def test_flights_cost_no_whole_days_but_a_long_drive_does():
    legs = [RouteLeg(100, 90), RouteLeg(900, 600), RouteLeg(300, 200)]
    assert travel_days_for(legs, "flight", 6) == [0, 0, 0]
    assert travel_days_for(legs, "road", 6) == [0, 2, 1]  # 90 min fits a day; 10 h at 6 h a day is 2; 200 min is 1



def test_the_day_home_is_named_by_the_way_home():
    from datetime import date
    from recommendation_system.scheduling.hub_trip import departure_day
    combined = departure_day(date(2026, 11, 8), 6, "Barcelona", "Chicago", coming_from="Paris")
    assert combined.kind == "departure" and combined.activities == []
    assert combined.stop_name == "Paris → Barcelona → Chicago"
    assert departure_day(date(2026, 11, 8), 6, "Barcelona", None).stop_name == "Barcelona → home"
