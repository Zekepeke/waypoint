import math
from datetime import date
from typing import Optional

import pytest

from app.errors import TripTooShort
from recommendation_system.domain import Bubble, Candidate, LatLng, Place, ResolvedStop, RouteLeg, ScoredCandidate
from recommendation_system.scheduling import PlanContext, allocate_days, plan_stay
from recommendation_system.scheduling.stay import time_stay_day
from recommendation_system.tests.fakes.places import opening_periods

MONDAY = date(2026, 11, 2)
TUESDAY = date(2026, 11, 3)
STOP = ResolvedStop(0, "Barcelona", "Barcelona", None, LatLng(41.39, 2.17), 9.0)


def ctx(config, pace: str = "moderate", max_drive: float = 6) -> PlanContext:
    return PlanContext(config=config, activities_per_day=config.pace[pace].activities_per_day,
                       max_drive_hours=max_drive)


def scored(config, place_id: str, lat: float, lng: float, place_type: str = "tourist_attraction",
           hours: str = "day", score: float = 4.0, rank: int = 1, bubble: int = 0) -> ScoredCandidate:
    place = Place(id=place_id, name=place_id, location=LatLng(lat, lng), types=(place_type,), primary_type=place_type,
                  opening_periods=opening_periods(hours))
    cand = Candidate(place=place, category=config.category_of(place_type, (place_type,)), segment="stop:0",
                     stop_index=0, bubble_index=bubble)
    return ScoredCandidate(candidate=cand, score=score, breakdown={}, reasons=[], status="suggested", rank=rank)


def meal_spots(config, lat: float = 41.39, lng: float = 2.171) -> list[ScoredCandidate]:
    cafes = [scored(config, f"c{i}", lat, lng, "cafe", "cafe", rank=50 + i) for i in range(4)]
    restaurants = [scored(config, f"r{i}", lat, lng, "restaurant", "restaurant", rank=60 + i) for i in range(8)]
    return cafes + restaurants


def test_opening_hours_handle_overnight_and_24h():
    bar = Place(id="b", name="b", location=LatLng(0, 0), opening_periods=opening_periods("night"))
    assert bar.is_open_for(1, 20 * 60, 22 * 60)
    assert bar.is_open_for(6, 23 * 60, 23 * 60 + 59)  # Saturday night, closing Sunday 02:00
    assert not bar.is_open_for(1, 10 * 60, 11 * 60)
    park = Place(id="p", name="p", location=LatLng(0, 0), opening_periods=opening_periods("always"))
    assert park.is_open_for(3, 0, 23 * 60)
    unknown = Place(id="u", name="u", location=LatLng(0, 0))
    assert unknown.is_open_for(3, 0, 60)


@pytest.mark.parametrize("pace", ["relaxed", "moderate", "packed"])
def test_pace_sets_activities_per_day_and_every_day_has_three_meals(config, pace):
    items = [scored(config, f"a{i}", 41.39 + i * 0.002, 2.17, rank=i + 1) for i in range(12)]
    [day] = plan_stay([TUESDAY], STOP, [], items, meal_spots(config), ctx(config, pace), 0)
    visits = [a for a in day.activities if not a.is_meal]
    meals = [a for a in day.activities if a.is_meal]
    assert len(visits) == config.pace[pace].activities_per_day
    assert [m.category for m in meals] == ["cafe", "restaurant", "restaurant"]  # breakfast, lunch, dinner
    assert meals[0].start_time >= "07:30" and day.activities[0] == meals[0]  # day starts with breakfast
    assert "12:00" <= meals[1].start_time <= "14:00"
    assert "18:30" <= meals[2].start_time <= "20:30"
    times = [a.start_time for a in day.activities]
    assert times == sorted(times)


def test_far_apart_parts_of_the_city_become_separate_days(config):
    # Two bubbles 8 km apart, three good places in each: one area per day.
    west = Bubble(0, 0, LatLng(41.39, 2.10), 2.0)
    east = Bubble(1, 0, LatLng(41.39, 2.20), 2.0)
    items = [scored(config, f"w{i}", 41.39, 2.10 + i * 0.002, rank=2 * i + 1, bubble=0) for i in range(3)]
    items += [scored(config, f"e{i}", 41.39, 2.20 + i * 0.002, rank=2 * i + 2, bubble=1) for i in range(3)]
    days = plan_stay([MONDAY, TUESDAY], STOP, [west, east], items, meal_spots(config), ctx(config, "relaxed"), 0)
    visited = [{a.place_id[0] for a in d.activities if not a.is_meal} for d in days]
    assert sorted(map(sorted, visited)) == [["e"], ["w"]]


def _row_of_bubbles(start_index: int, first_lng: float, count: int) -> list[Bubble]:
    """Neighboring 1 km bubbles along a line, ~1.7 km apart (0.02 deg of longitude at this latitude)."""
    return [Bubble(start_index + i, 0, LatLng(41.39, first_lng + 0.02 * i), 1.0) for i in range(count)]


def test_a_day_explores_a_zone_of_neighboring_bubbles_not_a_single_one(config):
    old_town = _row_of_bubbles(0, 2.10, 4)
    outskirts = _row_of_bubbles(4, 2.30, 4)  # ~10 km east
    items = [scored(config, f"old{b.index}", b.center.lat, b.center.lng, score=4.5, rank=b.index + 1, bubble=b.index)
             for b in old_town]
    items += [scored(config, f"out{b.index}", b.center.lat, b.center.lng, score=4.0, rank=b.index + 1, bubble=b.index)
              for b in outskirts]
    [day] = plan_stay([TUESDAY], STOP, old_town + outskirts, items, meal_spots(config), ctx(config, "relaxed"), 0)
    visits = [a.place_id for a in day.activities if not a.is_meal]
    assert len(visits) == 3
    assert all(v.startswith("old") for v in visits)  # the best part of the city, not split across both
    assert len(set(visits)) == 3  # three different bubbles in one day


def test_a_highlight_its_zone_cannot_hold_moves_to_the_neighboring_day(config):
    dense = _row_of_bubbles(0, 2.10, 4)  # four highlights, but a relaxed day only holds three
    quiet = _row_of_bubbles(4, 2.18, 4)  # right next door, nothing special
    items = [scored(config, f"top{i}", b.center.lat, b.center.lng, score=4.9 - 0.1 * i, rank=i + 1, bubble=b.index)
             for i, b in enumerate(dense)]
    items += [scored(config, f"meh{i}", b.center.lat, b.center.lng, score=3.0, rank=10 + i, bubble=b.index)
              for i, b in enumerate(quiet)]
    days = plan_stay([MONDAY, TUESDAY], STOP, dense + quiet, items, meal_spots(config), ctx(config, "relaxed"), 0)
    scheduled = {a.place_id for d in days for a in d.activities if not a.is_meal}
    assert {"top0", "top1", "top2", "top3"} <= scheduled  # top3 (the edge bubble) went to the quiet day


def test_place_closed_that_day_moves_to_a_day_it_is_open(config):
    museum = scored(config, "museum", 41.39, 2.17, "museum", "museum", rank=1)  # closed Mondays
    landmark = scored(config, "landmark", 41.391, 2.17, rank=2)
    days = plan_stay([MONDAY, TUESDAY], STOP, [], [museum, landmark], [], ctx(config), 0)
    by_day = {d.date: [a.place_id for a in d.activities] for d in days}
    assert "museum" not in by_day[MONDAY]
    assert "museum" in by_day[TUESDAY]
    assert museum.scheduled_date == "2026-11-03"


def test_place_that_never_fits_stays_suggested(config):
    museum = scored(config, "museum", 41.39, 2.17, "museum", "museum")
    [day] = plan_stay([MONDAY], STOP, [], [museum], [], ctx(config), 0)
    assert all(a.is_meal for a in day.activities)
    assert museum.status == "suggested"


def test_slots_freed_by_unfittable_places_are_backfilled(config):
    museums = [scored(config, f"m{i}", 41.39, 2.17 + i * 0.001, "museum", "museum", score=4.9, rank=i + 1)
               for i in range(3)]  # all closed on Mondays
    sights = [scored(config, f"s{i}", 41.39, 2.17 + i * 0.001, score=3.5, rank=10 + i) for i in range(3)]
    [day] = plan_stay([MONDAY], STOP, [], museums + sights, [], ctx(config, "relaxed"), 0)
    assert sorted(a.place_id for a in day.activities if not a.is_meal) == ["s0", "s1", "s2"]
    assert all(m.status == "suggested" for m in museums)


def test_spare_days_go_to_the_more_attractive_stop_not_to_a_slower_drive(config):
    legs = [RouteLeg(500, 300), RouteLeg(400, 240)]  # 5h and 4h of driving
    stays, stretches = allocate_days(10, [0, 1, 2], legs, [1], 2, {1: 30.0, 2: 10.0}, ctx(config))
    assert [s.days for s in stretches] == [1, 1]  # each drive fits in a day, so it takes one
    assert stays[1] >= 1 and stays[2] >= 1
    assert stays[1] <= max(1, stays[2] * 2 // 3)  # the more appealing stop still stays at most 2/3 of the destination
    assert sum(stays.values()) + sum(s.days for s in stretches) == 10


def test_a_long_drive_takes_only_the_days_it_needs_and_the_rest_is_a_stay(config):
    legs = [RouteLeg(1500, 13 * 60)]
    stays, stretches = allocate_days(10, [0, 1], legs, [], 1, {1: 5.0}, ctx(config, max_drive=6))
    # 13h at 6h a day: two days of 6.5h (within drive_overrun_min), not 6h, 6h and a 1h stub; not slowed to fill
    assert stretches[0].days == 2
    assert stays[1] == 8


def test_an_added_stops_stay_is_at_most_two_thirds_of_the_destinations(config):
    legs = [RouteLeg(200, 120)] * 3  # short hops: nothing to slow, every spare day is a stay
    for total in (8, 11, 14, 20):
        stays, _ = allocate_days(total, [0, 1, 2, 3], legs, [1, 2], 3, {1: 50.0, 2: 50.0, 3: 5.0}, ctx(config))
        assert all(stays[s] <= max(1, stays[3] * 2 // 3) for s in (1, 2)), (total, stays)
        assert all(n >= 1 for n in stays.values())


def test_more_added_stops_share_the_days_and_the_cap_follows_the_destination(config):
    one = allocate_days(14, [0, 1, 2], [RouteLeg(200, 120)] * 2, [1], 2, {1: 10.0, 2: 10.0}, ctx(config))[0]
    two = allocate_days(14, [0, 1, 2, 3], [RouteLeg(200, 120)] * 3, [1, 2], 3, {1: 10.0, 2: 10.0, 3: 10.0},
                        ctx(config))[0]
    assert one[2] > two[3] >= max(two[1], two[2])  # with another stop the destination keeps the most, just fewer
    assert two[3] * 2 // 3 >= max(two[1], two[2])


def test_a_round_trips_turning_point_is_its_main_destination(config):
    legs = [RouteLeg(300, 180), RouteLeg(300, 180), RouteLeg(300, 180)]  # 0 -> 1 -> 2 -> 0
    stays, _ = allocate_days(12, [0, 1, 2, 0], legs, [1, 2], None, {1: 20.0, 2: 20.0}, ctx(config))
    big, small = max(stays[1], stays[2]), min(stays[1], stays[2])
    assert small <= max(1, big * 2 // 3)


def test_each_driving_day_goes_as_far_as_the_daily_maximum_and_ends_at_a_hotel(config):
    from recommendation_system.scheduling.road_trip import Stretch, place_overnights

    def hotel(km: float) -> ScoredCandidate:
        place = Place(id=f"h{km}", name=f"h{km}", location=LatLng(35.0, -100.0), types=("lodging",),
                      primary_type="lodging", town=f"Town{km:.0f}")
        return ScoredCandidate(Candidate(place, "lodging", "route", along_route_km=km), 0.0, {}, [])

    stretch = Stretch(0, 1, 16 * 60, 0.0, 1440.0, days=3)  # 90 km/h; 6h a day is 540 km
    nights = place_overnights(stretch, [hotel(100), hotel(480), hotel(530), hotel(800)], [], ctx(config, max_drive=6))
    assert nights[0].km == 530 and nights[0].name == "Town530"  # the best-served town just short of the limit
    assert nights[1].km == pytest.approx(1070)  # no hotel in reach: still as far as the limit allows
    assert all(b - a <= 540 + 1e-6 for a, b in zip([0.0] + [n.km for n in nights], [n.km for n in nights]))


def test_must_visit_stops_shorten_the_drive_that_day_when_later_days_can_make_it_up(config):
    from recommendation_system.scheduling.road_trip import Stretch, place_overnights

    place = Place(id="m", name="m", location=LatLng(35.0, -100.0), types=("museum",), primary_type="museum")
    must = ScoredCandidate(Candidate(place, "museum", "route", along_route_km=300, must_visit=True), 5.0, {}, [])
    stretch = Stretch(0, 1, 800 / 90 * 60, 0.0, 800.0, days=2)  # 90 km/h, 6h a day is 540 km: 260 km of slack
    plain = place_overnights(stretch, [], [], ctx(config, max_drive=6))
    with_must = place_overnights(stretch, [], [], ctx(config, max_drive=6), [must])
    assert with_must[0].km < plain[0].km


def test_every_added_stop_needs_a_night_so_two_days_are_too_few(config):
    legs = [RouteLeg(500, 330), RouteLeg(500, 330)]  # 5.5h each: one day each
    with pytest.raises(TripTooShort):  # 2 driving days + a night at the stop and at the destination
        allocate_days(2, [0, 1, 2], legs, [1], 2, {1: 30.0, 2: 1.0}, ctx(config, max_drive=6))


def test_a_stop_we_added_ourselves_is_only_driven_past_without_room(config):
    legs = [RouteLeg(500, 330), RouteLeg(500, 330)]
    stays, stretches = allocate_days(3, [0, 1, 2], legs, [1], 2, {1: 30.0, 2: 1.0}, ctx(config, max_drive=6),
                                     required={0, 2})
    assert stays[1] == 0 and stays[2] == 1  # the traveler's destination gets its night, the extra stop doesn't
    assert [s.days for s in stretches] == [2]


def test_each_leg_spends_its_own_share_of_the_spare_days(config):
    legs = [RouteLeg(200, 120), RouteLeg(200, 120)]  # two short hops: 1 driving day + 1 night each
    stays, stretches = allocate_days(8, [0, 1, 2], legs, [1], 2, {1: 20.0, 2: 20.0}, ctx(config, max_drive=6))
    assert [s.days for s in stretches] == [1, 1]  # too short to slow down
    assert stays[1] == 2 and stays[2] == 4  # an equal share each, then the stop is capped at 2/3 of the destination
    assert sum(stays.values()) + sum(s.days for s in stretches) == 8


def test_trip_too_short_for_the_drive(config):
    with pytest.raises(TripTooShort):
        allocate_days(2, [0, 1], [RouteLeg(1500, 13 * 60)], [], 1, {1: 1.0}, ctx(config, max_drive=6))


def test_fast_food_is_never_a_meal(config):
    items = [scored(config, f"a{i}", 41.39 + i * 0.002, 2.17, rank=i + 1) for i in range(3)]
    fast = [scored(config, f"mcd{i}", 41.39, 2.17, "fast_food_restaurant", "restaurant", rank=40 + i) for i in range(5)]
    fast[0].place.types = ("fast_food_restaurant", "restaurant")
    good = scored(config, "tapas", 41.395, 2.17, "spanish_restaurant", "restaurant", rank=90)
    [day] = plan_stay([TUESDAY], STOP, [], items, fast + [good], ctx(config, "relaxed"), 0)
    meal_ids = [a.place_id for a in day.activities if a.is_meal]
    assert not any(pid and pid.startswith("mcd") for pid in meal_ids)
    assert "tapas" in meal_ids


def _spot(config, place_id: str, at: LatLng, north_km: float, east_km: float, score: float, rank: int,
          bubble: int) -> ScoredCandidate:
    from recommendation_system import geo
    p = geo.offset_km(at, north_km, east_km)
    return scored(config, place_id, p.lat, p.lng, score=score, rank=rank, bubble=bubble)


def _corner_city(config, corners: int, radius_km: float, fillers: int):
    """`corners` great spots evenly around a city center, each with a bubble of lesser places around it."""
    from recommendation_system import geo
    center = LatLng(41.39, 2.17)
    bubbles, items = [], []
    for i in range(corners):
        angle = 2 * math.pi * i / corners
        at = geo.offset_km(center, radius_km * math.cos(angle), radius_km * math.sin(angle))
        bubbles.append(Bubble(i, 0, at, 1.0))
        items.append(_spot(config, f"star{i}", at, 0, 0, 4.8 - 0.01 * i, i + 1, i))
        items += [_spot(config, f"near{i}_{j}", at, 0.3 * math.cos(j), 0.3 * math.sin(j), 3.6 - 0.01 * j,
                        100 + i * fillers + j, i) for j in range(fillers)]
    return bubbles, items


def _visits(day) -> list[str]:
    return [a.place_id for a in day.activities if not a.is_meal]


def test_five_great_spots_at_the_corners_each_anchor_a_day(config):
    bubbles, items = _corner_city(config, corners=5, radius_km=6, fillers=6)
    dates = [date(2026, 11, 2 + i) for i in range(5)]
    days = plan_stay(dates, STOP, bubbles, items, meal_spots(config), ctx(config, "moderate"), 0)
    for day in days:
        stars = [v for v in _visits(day) if v.startswith("star")]
        assert len(stars) == 1  # one corner per day: they're too far apart to share a day
        corner = stars[0][4:]
        assert all(v == stars[0] or v.startswith(f"near{corner}_") for v in _visits(day))  # built around it
    assert {v for d in days for v in _visits(d) if v.startswith("star")} == {f"star{i}" for i in range(5)}


def test_longer_trips_spend_several_days_around_each_pillar(config):
    bubbles, items = _corner_city(config, corners=3, radius_km=6, fillers=8)
    dates = [date(2026, 11, 2 + i) for i in range(6)]
    days = plan_stay(dates, STOP, bubbles, items, meal_spots(config), ctx(config, "relaxed"), 0)
    corner_of_day = []
    for day in days:
        corners = {v[4] if v.startswith("star") else v[4] for v in _visits(day)}
        assert len(corners) == 1  # each day stays around one pillar
        corner_of_day.append(corners.pop())
    assert sorted(corner_of_day) == ["0", "0", "1", "1", "2", "2"]  # two days around each


def test_each_day_is_one_section_built_around_its_best_place(config):
    from recommendation_system.scheduling.regions import plan_day_zones
    bubbles, items = _corner_city(config, corners=6, radius_km=6, fillers=6)
    for days in (1, 3, 6):
        zones = plan_day_zones(items, bubbles, days, 5, config)
        assert len(zones) == days  # one section per day
        section_ids = [{sc.place.id for sc in z.places} for z in zones]
        assert sum(len(ids) for ids in section_ids) == len(items)  # sections split the places, no overlap
        assert len(set().union(*section_ids)) == len(items)
        for zone in zones:
            assert zone.pillar is min(zone.places, key=lambda sc: sc.rank)  # the section's best place
            assert zone.picks[0] is zone.pillar


def test_rich_areas_split_into_more_sections_than_quiet_ones(config):
    """When the old town can't fill every day, it gets most of them and the suburbs share one."""
    from recommendation_system.scheduling.regions import plan_day_zones
    rich = _row_of_bubbles(0, 2.10, 4)    # old town: highlights in every bubble, about two days' worth
    quiet = _row_of_bubbles(4, 2.30, 4)   # suburbs ~10 km east: one modest place per bubble
    items = [scored(config, f"rich{b.index}_{j}", b.center.lat, b.center.lng + 0.001 * j, score=4.8 - 0.01 * j,
                    rank=b.index * 10 + j + 1, bubble=b.index) for b in rich for j in range(2)]
    items += [scored(config, f"quiet{b.index}", b.center.lat, b.center.lng, score=2.8, rank=200 + b.index,
                     bubble=b.index) for b in quiet]
    zones = plan_day_zones(items, rich + quiet, 3, 3, config)
    pillars = [z.pillar.place.id for z in zones]
    assert sum(p.startswith("rich") for p in pillars) == 2  # the old town gets two days
    assert sum(p.startswith("quiet") for p in pillars) == 1  # the suburbs share one


def test_an_outskirt_full_of_filler_does_not_earn_a_day_over_a_rich_center(config):
    """A big city has hundreds of places just above the threshold. A far bubble full of them must not
    outweigh a center full of highlights: only places that could make the trip count toward a day."""
    from recommendation_system.scheduling.regions import plan_day_zones
    rich = _row_of_bubbles(0, 2.10, 3)    # center: highlights in every bubble
    filler = _row_of_bubbles(3, 2.40, 1)  # ~25 km out: 60 places a little over the threshold
    items = [scored(config, f"rich{b.index}_{j}", b.center.lat, b.center.lng + 0.001 * j, score=4.7 - 0.01 * j,
                    rank=b.index * 10 + j + 1, bubble=b.index) for b in rich for j in range(6)]
    items += [scored(config, f"filler{j}", filler[0].center.lat, filler[0].center.lng + 0.0001 * j,
                     score=config.scoring.threshold + 0.6, rank=100 + j, bubble=filler[0].index) for j in range(60)]
    zones = plan_day_zones(items, rich + filler, 3, 4, config)
    assert all(z.pillar.place.id.startswith("rich") for z in zones)


def test_a_bubble_too_rich_for_one_day_is_split_so_its_districts_get_their_own_days(config):
    from recommendation_system.scheduling.regions import plan_day_zones
    center = Bubble(0, 0, LatLng(41.39, 2.17), 3.0)  # one big bubble holding two districts 2 km apart
    old_town = [_spot(config, f"old{i}", center.center, -1.0, 0.1 * i, 4.9 - 0.01 * i, i + 1, 0) for i in range(5)]
    district = [_spot(config, f"new{i}", center.center, 1.0, 0.1 * i, 4.8 - 0.01 * i, 10 + i, 0) for i in range(5)]
    outskirts = Bubble(1, 0, LatLng(41.39, 2.26), 3.0)  # ~7.5 km east
    quiet = [_spot(config, f"edge{i}", outskirts.center, 0, 0.1 * i, 3.0, 50 + i, 1) for i in range(4)]
    zones = plan_day_zones(old_town + district + quiet, [center, outskirts], 3, 5, config)
    pillars = sorted(z.pillar.place.id for z in zones)
    assert pillars == ["edge0", "new0", "old0"]  # old town and the next district each anchor a day
    old_day = next(z for z in zones if z.pillar.place.id == "old0")
    assert {sc.place.id for sc in old_day.picks} == {f"old{i}" for i in range(5)}


def test_days_report_their_pillar_and_section(config):
    bubbles, items = _corner_city(config, corners=2, radius_km=6, fillers=4)
    days = plan_stay([MONDAY, TUESDAY], STOP, bubbles, items, meal_spots(config), ctx(config, "relaxed"), 0)
    for day in days:
        assert day.pillar_place_id in _visits(day)
        assert day.pillar_name == day.pillar_place_id  # the test places are named by id
        assert day.section is not None and len(day.section.bubbles) == 1 and day.section.places == 5


def test_a_city_on_the_way_fills_one_stop_not_the_whole_driving_day(config):
    from recommendation_system.scheduling.road_trip import _choose_stops

    def on_road(place_id: str, km: float, score: float, rank: int) -> ScoredCandidate:
        sc = scored(config, place_id, 35.0, -101.0, score=score, rank=rank)
        sc.candidate.segment, sc.candidate.along_route_km, sc.candidate.detour_km = "route", km, 2.0
        return sc

    city = [on_road(f"city{i}", 200 + i, 4.8 - 0.01 * i, i + 1) for i in range(10)]  # a town at km 200 with 10 great spots
    roadside = [on_road(f"road{k}", km, 3.9, 20 + k) for k, km in enumerate([60, 330, 420])]  # good places elsewhere
    stops = _choose_stops(city + roadside, lo=0, hi=450, minutes=360, every_min=120, taken=set())
    names = [s.sc.place.id for s in stops]
    assert len(names) == 3  # one stop per 2 hours of a 6-hour drive
    assert sum(n.startswith("city") for n in names) == 1  # the town gets its best spot, not the day
    assert [s.along_km for s in stops] == sorted(s.along_km for s in stops)


def _road_place(config, place_id: str, km: float, score: float = 4.0, rank: int = 1, place_type: str = "tourist_attraction",
                hours: str = "day", website: bool = False, address: Optional[str] = None) -> ScoredCandidate:
    sc = scored(config, place_id, 35.0, -101.0, place_type, hours, score=score, rank=rank)
    sc.candidate.segment, sc.candidate.along_route_km, sc.candidate.detour_km = "route", km, 1.0
    sc.place.website, sc.place.address = ("https://example.com" if website else None), address
    return sc


def test_overnights_move_to_the_best_served_town_within_reach(config):
    from recommendation_system.scheduling.road_trip import Stretch, place_overnights

    stretch = Stretch(0, 1, minutes=900, km_from=0, km_to=900, days=2)  # 15 h of driving, 1 min per km
    lonely_motel = _road_place(config, "motel", 450, place_type="lodging", address="1 Hwy 287, Estelline, TX 79233, USA")
    city = [_road_place(config, f"hotel{i}", 495 + i, place_type="lodging", website=True,
                        address=f"{i} I-40, Amarillo, TX 79101, USA") for i in range(6)]
    far_city = [_road_place(config, f"far{i}", 700 + i, place_type="lodging", website=True,
                            address=f"{i} Main St, Tucumcari, NM 88401, USA") for i in range(9)]
    [night] = place_overnights(stretch, [lonely_motel] + city + far_city, [], ctx(config, max_drive=9))
    assert 495 <= night.km <= 501  # moved 45-50 min from the even split to the real town
    assert night.name == "Amarillo"  # Tucumcari is bigger but 4 h past the split, beyond overnight_flex_min


def test_road_meals_balance_quality_against_timing(config):
    from recommendation_system.scheduling.road_trip import _pick_road_meal, _RouteDay

    clock = _RouteDay(TUESDAY, 0, 400, 1.0, ctx(config))
    eta = lambda km: 9 * 60 + km  # leave at 09:00, 1 minute per km
    on_time_but_poor = _road_place(config, "gas station grill", 180, score=2.5, place_type="restaurant", hours="restaurant")
    great_a_bit_late = _road_place(config, "big texan", 270, score=4.5, place_type="restaurant", hours="restaurant")
    great_too_late = _road_place(config, "too late", 380, score=4.9, place_type="restaurant", hours="restaurant")
    pick = _pick_road_meal("Lunch", config.meals.lunch, [on_time_but_poor, great_a_bit_late, great_too_late],
                           0, 400, eta, clock)
    assert pick is not None and pick.sc.place.id == "big texan"  # 13:30, half an hour off the ideal: worth it
    # 15:20 is past the window even with meal_flex_min, however good the place.


def test_stops_on_driving_days_are_kept_short_unless_a_top_sight(config):
    from recommendation_system.scheduling.road_trip import _RouteDay

    clock = _RouteDay(TUESDAY, 0, 400, 1.0, ctx(config))
    trail = _road_place(config, "trailhead", 100, place_type="hiking_area")  # 120 min on a stay day
    full = config.visit_minutes("nature", "hiking_area")
    assert full == 120 and clock.visit_min(trail) == min(full, config.road_trip.max_stop_min)
    trail.candidate.landmark = True
    assert clock.visit_min(trail) == min(full, config.road_trip.max_highlight_stop_min)


def test_food_excluded_keeps_meals_and_picks_closest_quick_location(config):
    items = [scored(config, f"a{i}", 41.39 + i * 0.001, 2.17, rank=i + 1) for i in range(3)]
    far_gourmet = scored(config, "far_gourmet", 41.401, 2.17, "restaurant", "restaurant", rank=1)
    near_quick = scored(config, "near_quick", 41.3905, 2.17, "cafe", "cafe", rank=50)

    normal_ctx = ctx(config, "relaxed")
    [normal_day] = plan_stay([TUESDAY], STOP, [], items, [far_gourmet, near_quick], normal_ctx, 0)
    normal_meals = [a.place_id for a in normal_day.activities if a.is_meal]
    assert "far_gourmet" in normal_meals

    excluded_ctx = ctx(config, "relaxed")
    excluded_ctx.food_excluded = True
    [excluded_day] = plan_stay([TUESDAY], STOP, [], items, [far_gourmet, near_quick], excluded_ctx, 0)
    excluded_meals = [a.place_id for a in excluded_day.activities if a.is_meal]
    assert len(excluded_meals) == 3
    assert "near_quick" in excluded_meals


def test_food_preferred_allows_wider_search_radius_for_destination_dining(config):
    items = [scored(config, f"a{i}", 41.39 + i * 0.001, 2.17, rank=i + 1) for i in range(3)]
    far_destination = scored(config, "destination_dining", 41.412, 2.17, "restaurant", "restaurant", rank=1)
    plain_local = scored(config, "plain_local", 41.394, 2.17, "restaurant", "restaurant", rank=99)

    normal_ctx = ctx(config, "relaxed")
    [normal_day] = plan_stay([TUESDAY], STOP, [], items, [far_destination, plain_local], normal_ctx, 0)
    assert "plain_local" in [a.place_id for a in normal_day.activities if a.is_meal]

    pref_ctx = ctx(config, "relaxed")
    pref_ctx.food_preferred = True
    [pref_day] = plan_stay([TUESDAY], STOP, [], items, [far_destination, plain_local], pref_ctx, 0)
    assert "destination_dining" in [a.place_id for a in pref_day.activities if a.is_meal]


def test_a_meal_spot_must_still_be_open_once_the_traveler_gets_there(config):
    """Opening hours are checked at the meal's real start, travel included: a dinner spot open at 19:45 but
    closing at 21:00 isn't picked when getting there pushes the 75-minute dinner past closing."""
    from recommendation_system import geo
    from recommendation_system.places.opening_hours import parse_opening_hours
    from recommendation_system.scheduling.day_clock import DayClock

    here = LatLng(41.39, 2.17)
    there = geo.offset_km(here, 3.0, 0.0)  # both spots the same distance away
    closes_at_nine = scored(config, "closes_21", there.lat, there.lng, "restaurant", "restaurant", rank=1)
    closes_at_nine.place.opening_periods = parse_opening_hours("Mo-Su 11:00-21:00")
    open_late = scored(config, "open_late", there.lat, there.lng, "restaurant", "restaurant", rank=2)
    open_late.place.opening_periods = parse_opening_hours("Mo-Su 11:00-23:30")
    clock = DayClock(TUESDAY, ctx(config), meal_pool=[closes_at_nine, open_late])
    clock.location, clock.t = here, 19 * 60 + 45

    clock.eat("Dinner", config.meals.dinner)

    dinner = clock.activities[-1]
    assert dinner.place_id == "open_late"
    assert dinner.travel_minutes_from_previous > 0


def test_a_drive_a_little_over_the_daily_maximum_is_one_long_day_not_a_stub():
    from recommendation_system.domain import driving_days

    assert driving_days(6.4 * 60, 6 * 60, 60) == 1  # El Paso to Phoenix: one day, not 5h40 and then 45 min
    assert driving_days(7.5 * 60, 6 * 60, 60) == 2  # well over: two days
    assert driving_days(6.4 * 60, 6 * 60) == 2  # without the allowance, as before


def test_a_drive_that_would_leave_the_last_day_a_stub_is_split_equally(config):
    from recommendation_system.scheduling.road_trip import Stretch, place_overnights

    stretch = Stretch(0, 1, 7.5 * 60, 0.0, 675.0, days=2)  # 90 km/h; 6h a day would leave 1.5h for the second
    [night] = place_overnights(stretch, [], [], ctx(config, max_drive=6))
    assert night.km == pytest.approx(337.5)  # 3h45 each


def test_a_slightly_long_leg_is_one_driving_day_in_the_trip(config):
    legs = [RouteLeg(580, 6.4 * 60)]
    stays, stretches = allocate_days(5, [0, 1], legs, [], 1, {1: 5.0}, ctx(config, max_drive=6))
    assert stretches[0].days == 1 and stays[1] == 4  # the day a stub would have taken goes to the destination


# ---- a day's pillar keeps its hours; visits take as long as the place does ----


def _museum_day(config):
    """A museum day as in Chicago: the best museum (the pillar) and three others with no hours of their own (so the
    museum's usual 10-17), and two sights seen in minutes, open all day."""
    from recommendation_system.engine import _give_usual_hours

    pillar = scored(config, "field", 41.866, -87.617, "museum", "museum", score=6, rank=1)
    others = [scored(config, f"m{i}", 41.866 + 0.004 * i, -87.617, "museum", "museum", score=4, rank=2 + i)
              for i in range(3)]
    quick = [scored(config, f"art{i}", 41.867 + 0.001 * i, -87.618, "public_art", "always", score=3, rank=6 + i)
             for i in range(2)]
    for sc in [pillar] + others:
        sc.place.opening_periods = None
    _give_usual_hours([sc.candidate for sc in [pillar] + others + quick], config)
    return pillar, others, quick


def test_a_days_pillar_gets_its_hours_before_the_places_that_would_take_them(config):
    from recommendation_system.scheduling import stay

    pillar, others, quick = _museum_day(config)
    items = [pillar] + others + quick
    old = stay._time_in_order(TUESDAY, stay.nearest_neighbor_order(items), ctx(config), None, None)
    assert pillar in old[2]  # nearest-first: the morning went elsewhere, the other museums took 10-17, the pillar out

    acts, placed, unplaced = time_stay_day(TUESDAY, items, ctx(config), None, pillar=pillar)
    assert pillar in placed
    by_id = {a.place_id: a for a in acts if a.place_id}
    assert by_id["field"].start_time == "10:00"  # as it opens
    assert all(by_id[sc.place.id].end_time <= "10:00" for sc in quick if sc.place.id in by_id)  # the morning used


def test_a_day_whose_pillar_fits_anyway_is_timed_as_before(config):
    items = [scored(config, f"p{i}", 41.39 + i * 0.001, 2.17, rank=i + 1) for i in range(4)]
    plain = time_stay_day(TUESDAY, items, ctx(config), None)
    with_pillar = time_stay_day(TUESDAY, items, ctx(config), None, pillar=items[0])
    assert [a.place_id for a in plain[0]] == [a.place_id for a in with_pillar[0]]


def test_visits_take_as_long_as_the_place_does(config):
    from recommendation_system.scheduling.timing import visit_minutes

    def place(category: str, primary_type: str, summary: str, notability: int = 2) -> ScoredCandidate:
        sc = scored(config, summary, 0, 0, primary_type)
        sc.candidate.category, sc.place.summary, sc.place.notability = category, summary, notability
        return sc

    assert visit_minutes(place("landmark", "historical_landmark", "war memorial in Texas"), config) == 15
    assert visit_minutes(place("landmark", "tourist_attraction", "skyscraper in Chicago"), config) == 30
    assert visit_minutes(place("worship", "church", "cathedral in Spain"), config) == 45
    assert visit_minutes(place("landmark", "historical_landmark", "castle in Scotland"), config) == 90
    assert visit_minutes(place("museum", "museum", "natural history museum"), config) == 120
    # world-famous: at least its category's time (the Statue of Liberty is a statue, not a quarter-hour stop)
    assert visit_minutes(place("landmark", "tourist_attraction", "colossal statue in New York", 120), config) == 60


def test_a_long_driving_day_keeps_its_highlights_as_quick_stops(config):
    from recommendation_system.scheduling.road_trip import _Ends, _Stop, _fit_day

    road_meals = [_road_place(config, f"diner{k}", k, place_type="restaurant", hours="restaurant", rank=100 + k)
                  for k in range(0, 676, 25)]

    class Road:
        def activities(self, name: str) -> list:
            return []

        def meals(self, name: str) -> list:
            return road_meals if name == "route" else []

    def stops() -> list:
        out = []
        for i, km in enumerate((80, 250, 420, 590)):
            sc = _road_place(config, f"sight{i}", km, score=5 - i * 0.1, place_type="national_park")
            sc.candidate.landmark = True
            out.append(_Stop(sc, km, 1.0))
        return out

    def seen(cfg) -> list:
        clock = _fit_day(TUESDAY, 0, 675, 450 / 675, stops(), Road(), _Ends(), ctx(cfg))  # 7.5 h of driving
        return [a for a in clock.activities if a.name.startswith("sight")]

    no_quick = config.model_copy(update={"road_trip": config.road_trip.model_copy(update={
        "short_stop_min": config.road_trip.max_stop_min,
        "short_highlight_stop_min": config.road_trip.max_highlight_stop_min})})
    quick = seen(config)
    assert len(quick) > len(seen(no_quick)) and len(quick) >= 3  # more of them, each seen briefly
    longest = config.road_trip.short_highlight_stop_min
    assert all(int(a.end_time[:2]) * 60 + int(a.end_time[3:]) - int(a.start_time[:2]) * 60 - int(a.start_time[3:])
               <= longest for a in quick)
