"""The rules the stored destination list is built by (places/destination_rules.py): which places are worth a trip of
their own, their tier, score and reason, and how far a big city reaches."""

from __future__ import annotations

import pytest

from recommendation_system.domain import LatLng
from recommendation_system.geo import offset_km
from recommendation_system.places.destination_rules import (
    NATIONAL_PARK,
    SETTLEMENT,
    SKI_AREA,
    WORLD_HERITAGE,
    ATTRACTION,
    Found,
    near_a_sight,
    rate,
)

DALLAS = LatLng(32.7767, -96.797)
PARIS = LatLng(48.8566, 2.3522)
MOAB = LatLng(38.5733, -109.5498)


def town(qid, name, at, pop, fame, *, guide=0, **signals) -> Found:
    return Found(qid=qid, name=name, location=at, kind=SETTLEMENT, fame=fame, population=pop, country="us",
                 description=signals.pop("description", "city in the United States"), guide_chars=guide,
                 **signals)


def sight(qid, name, at, fame, kind=NATIONAL_PARK, **signals) -> Found:
    return Found(qid=qid, name=name, location=at, kind=kind, fame=fame, country="us",
                 description=signals.pop("description", "national park"), **signals)


def rated(found, config):
    return {p.name: p for p in rate(found, config)}


@pytest.fixture
def dallas_area():
    return [
        town("Q16557", "Dallas", DALLAS, 1_300_000, 200, guide=50_000),
        town("Q51684", "Irving", offset_km(DALLAS, 2, -15), 256_000, 74, guide=17_000),
        town("Q49268", "Garland", offset_km(DALLAS, 12, 15), 246_000, 72, guide=11_000),
        town("Q16568", "Fort Worth", offset_km(DALLAS, -5, -50), 950_000, 120, guide=40_000),
        town("Q9", "Bigtown", offset_km(DALLAS, 300, 0), 1_200_000, 70, guide=20_000),
        town("Q10", "Dallas County", offset_km(DALLAS, 1, 1), 2_600_000, 80, description="county in Texas"),
        sight("Q11", "Reunion Tower", offset_km(DALLAS, 1, 0), 40, kind=ATTRACTION, description="tower in Dallas"),
    ]


# ---- cities by size ----------------------------------------------------------------------------------------------


def test_cities_are_tiered_by_population_and_fame(dallas_area, config):
    places = rated(dallas_area, config)
    assert places["Dallas"].tier == "major"  # a million and up, and globally recognized
    assert places["Fort Worth"].tier == "medium"
    assert places["Bigtown"].tier == "medium"  # a million people, but not known worldwide: not a major city
    assert "Dallas County" not in places  # a county is not a place to go


def test_a_big_city_takes_in_its_suburbs(dallas_area, config):
    places = rated(dallas_area, config)
    assert "Irving" not in places and "Garland" not in places  # part of Dallas, not trips of their own
    assert places["Dallas"].extent_km > 22  # its reach grew with them, as a metro area's does
    assert "Fort Worth" in places  # a city of its own, beyond Dallas' reach
    assert "Reunion Tower" not in places  # a sight in a city kept is what that city has to see


def test_a_metro_area_reaches_further_than_its_city_alone(config):
    la = LatLng(34.0522, -118.2437)
    around = [town(f"Q{i}", f"Suburb {i}", offset_km(la, 30 * (i % 2 * 2 - 1), 10 * i - 50), 300_000, 50)
              for i in range(1, 10)]
    alone = rated([town("Q65", "Los Angeles", la, 3_900_000, 250)], config)["Los Angeles"].extent_km
    metro = rated([town("Q65", "Los Angeles", la, 3_900_000, 250), *around], config)["Los Angeles"].extent_km
    assert metro > alone and metro <= config.destinations.max_extent_km


def test_a_place_inside_a_city_that_is_a_trip_of_its_own_stays(config):
    paris = town("Q90", "Paris", PARIS, 2_100_000, 300, guide=80_000, capital=True)
    versailles = town("Q621", "Versailles", offset_km(PARIS, -5, -16), 84_000, 126, guide=34_000,
                      description="commune in Yvelines, France")
    palace = sight("Q2946", "Palace of Versailles", offset_km(PARIS, -6, -16), 150, kind=WORLD_HERITAGE,
                   description="royal residence in France")
    places = rated([paris, versailles, palace], config)
    assert places["Paris"].extent_km > 16  # Versailles is within Paris' reach...
    assert places["Versailles"].tier == "town"  # ...but a trip of its own
    assert places["Versailles"].worth_reason == "World Heritage town"
    assert places["Paris"].worth_reason == "Capital city"


def test_two_entries_for_one_city_are_one_place(config):
    tokyo = town("Q1490", "Tokyo", LatLng(35.68, 139.69), 14_000_000, 300, guide=90_000)
    wards = town("Q7473516", "Tokyo", LatLng(35.69, 139.70), 9_700_000, 150, guide=90_000)
    assert [p.wikidata for p in rate([tokyo, wards], config) if p.name == "Tokyo"] == ["Q1490"]


# ---- smaller places: only when known for tourism -----------------------------------------------------------------


def test_a_small_town_is_kept_only_when_known_for_tourism(config):
    aspen_at = LatLng(39.19, -106.82)
    places = rated([
        town("Q1", "Aspen", aspen_at, 7_000, 81, guide=19_700),
        sight("Q2", "Aspen Mountain", offset_km(aspen_at, 1, 1), 12, kind=SKI_AREA, description="ski area"),
        town("Q3", "Plainville", LatLng(39.0, -99.3), 8_000, 45),  # famous enough on paper, but nothing to go for
        town("Q4", "Hallstatt", LatLng(47.56, 13.65), 741, 84, guide=20_200),
        town("Q5", "Tiny Resort", LatLng(45.0, 6.0), 2_000, 55, resort="spa", guide=8_000),
    ], config)
    assert places["Aspen"].tier == "town" and places["Aspen"].worth_reason == "Ski town"
    assert places["Hallstatt"].tier == "town"  # tiny, but with a long travel guide
    assert "Plainville" not in places
    assert places["Tiny Resort"].worth_reason == "Spa town"


def test_a_gateway_to_a_national_park_is_kept_and_says_so(config):
    places = rated([
        town("Q1", "Moab", MOAB, 5_400, 53, guide=17_000),
        sight("Q2", "Arches National Park", offset_km(MOAB, 8, 0), 60),
    ], config)
    assert places["Moab"].worth_reason == "Gateway to Arches National Park" and near_a_sight(places["Moab"])
    assert places["Arches National Park"].tier == "sight" and places["Arches National Park"].worth_reason == \
        "National park"


def test_a_small_town_with_a_stub_guide_and_no_draw_is_left_out(config):
    places = rated([town("Q1", "Somewhere", LatLng(40.0, -90.0), 9_000, 48, guide=2_500)], config)
    assert places == {}


def test_a_city_of_a_hundred_thousand_is_kept_as_a_small_city_when_there_is_something_to_go_for(config):
    places = rated([town("Q1", "Midcity", LatLng(41.0, -91.0), 120_000, 70, guide=20_000),
                    town("Q2", "Sprawlville", LatLng(42.0, -92.0), 180_000, 55, guide=1_500)], config)
    assert places["Midcity"].tier == "small" and places["Midcity"].worth_reason == "City"
    assert "Sprawlville" not in places  # people live there; nobody goes there for a trip


# ---- scores ------------------------------------------------------------------------------------------------------


def test_every_place_kept_has_a_score_out_of_100_and_the_best_come_first(dallas_area, config):
    places = rate([*dallas_area, town("Q1", "Moab", MOAB, 5_400, 53, guide=17_000),
                   sight("Q2", "Arches National Park", offset_km(MOAB, 8, 0), 60)], config)
    assert all(p.worth_score is not None and 0 <= p.worth_score <= 100 for p in places)
    assert [p.worth_score for p in places] == sorted((p.worth_score for p in places), reverse=True)
    assert places[0].name == "Dallas"


def test_an_english_wikivoyage_guide_raises_a_score(config):
    plain = rated([town("Q1", "A", LatLng(40, -90), 200_000, 200)], config)["A"].worth_score
    guided = rated([town("Q1", "A", LatLng(40, -90), 200_000, 200, guide=40_000)], config)["A"].worth_score
    assert guided > plain + 15


def test_a_town_known_for_tourism_near_a_big_city_stays_a_trip_of_its_own_outside_its_core(config):
    yokohama = LatLng(35.44, 139.64)
    places = rated([
        town("Q1", "Yokohama", yokohama, 3_700_000, 200, guide=60_000),
        town("Q2", "Hakone", offset_km(yokohama, -25, -50), 11_000, 41, guide=27_800, resort="tourist"),
        town("Q3", "Suburbtown", offset_km(yokohama, -10, -20), 60_000, 45, guide=16_000),
    ], config)
    assert places["Hakone"].tier == "town" and "Suburbtown" not in places


def test_a_county_seat_is_a_town_not_a_county(config):
    places = rated([town("Q1", "Key West", LatLng(24.56, -81.78), 26_000, 81, guide=54_000,
                         description="county seat of Monroe County, Florida, United States")], config)
    assert places["Key West"].tier == "town"


def test_a_place_with_no_country_code_takes_its_neighbors(config):
    found = [town("Q1", "Rotterdam", LatLng(51.92, 4.48), 660_000, 170, guide=65_000),
             town("Q2", "Delft", LatLng(52.01, 4.36), 104_000, 120, guide=30_000)]
    found[0].country, found[1].country = None, "nl"
    assert rated(found, config)["Rotterdam"].country_code == "nl"


def test_a_city_in_a_bigger_citys_core_is_part_of_it_however_famous(config):
    nyc = LatLng(40.7128, -74.006)
    places = rated([town("Q60", "New York City", nyc, 8_800_000, 300, guide=90_000),
                    town("Q18419", "Brooklyn", offset_km(nyc, -8, 4), 2_700_000, 160, guide=60_000)], config)
    assert "Brooklyn" not in places and places["New York City"].tier == "major"


def test_a_suburb_near_a_city_landmark_is_not_a_gateway_to_it(config):
    philly = LatLng(39.9526, -75.1652)
    places = rated([
        town("Q1345", "Philadelphia", philly, 1_600_000, 200, guide=70_000),
        sight("Q1", "Independence Hall", offset_km(philly, 0.5, 0.5), 60, kind=WORLD_HERITAGE,
              description="historic building in Philadelphia"),
        town("Q2", "Norristown", offset_km(philly, 20, -20), 35_000, 45, guide=6_000),
    ], config)
    assert "Norristown" not in places
