from __future__ import annotations

from datetime import date
from typing import Optional

from recommendation_system.domain import Candidate, LatLng, Place, ScoredCandidate
from recommendation_system.scheduling.timing import earliest_open
from recommendation_system.scheduling.weather_rules import (
    is_outdoor,
    needs_daylight,
    rain_chance,
    rainy_windows,
    sunset_minutes,
)
from recommendation_system.schemas import DayWeather


def _place(category: str, primary_type: Optional[str] = None, summary: Optional[str] = None) -> ScoredCandidate:
    place = Place(id=f"p-{category}-{primary_type}-{summary}", name="X", location=LatLng(41.39, 2.17),
                  primary_type=primary_type, types=(primary_type,) if primary_type else (), summary=summary)
    return ScoredCandidate(candidate=Candidate(place=place, category=category, segment="stop:0"), score=3.0,
                           breakdown={}, reasons=[])


def test_which_places_need_daylight_and_which_are_outdoors(config):
    for category in ("park", "nature", "beach"):
        assert needs_daylight(_place(category), config) and is_outdoor(_place(category), config)
    lookout = _place("viewpoint", "observation_deck")  # OSM viewpoints come in as observation decks
    assert needs_daylight(lookout, config) and is_outdoor(lookout, config)
    visitors = _place("viewpoint", "visitor_center")
    assert not needs_daylight(visitors, config) and not is_outdoor(visitors, config)
    plaza = _place("plaza")
    assert is_outdoor(plaza, config) and not needs_daylight(plaza, config)  # a square is fine after dark
    assert is_outdoor(_place("landmark", summary="Bronze statue of Columbus"), config)
    assert is_outdoor(_place("landmark", summary="Suspension bridge over the river"), config)
    assert not is_outdoor(_place("landmark", summary="Modernist apartment building"), config)
    assert not is_outdoor(_place("landmark", summary="Bridgeton history museum"), config)  # whole words only
    assert not is_outdoor(_place("museum"), config) and not is_outdoor(_place("landmark"), config)


def test_only_a_forecast_has_rainy_hours_and_they_merge():
    forecast = DayWeather(source="forecast", rainy_hours=[13, 9, 10, 14], sunset="2026-12-19T16:31",
                          max_precipitation_chance=80)
    assert rainy_windows(forecast) == [(540, 660), (780, 900)]
    assert rainy_windows(DayWeather(source="override", rainy_hours=[12])) == [(720, 780)]
    assert rainy_windows(DayWeather(source="typical", rainy_hours=[12])) == []
    assert rainy_windows(None) == []
    assert sunset_minutes(forecast) == 16 * 60 + 31
    assert rain_chance(forecast) == 80 and rain_chance(DayWeather(precipitation_likelihood=40)) == 40


def test_earliest_open_waits_out_the_rain(config):
    park = _place("park")
    monday = date(2026, 11, 2)
    assert earliest_open(park, monday, 9 * 60, 60, 20 * 60, 15) == 9 * 60
    # rain 10:00-12:00: a one-hour visit can't start at 9:15 (it would run into it), so it's after the rain
    assert earliest_open(park, monday, 9 * 60 + 15, 60, 20 * 60, 15, [(600, 720)]) == 720
    assert earliest_open(park, monday, 9 * 60, 60, 20 * 60, 15, [(600, 720)]) == 9 * 60  # done before it starts
    assert earliest_open(park, monday, 11 * 60, 60, 12 * 60 + 30, 15, [(600, 720)]) is None  # no room after it
