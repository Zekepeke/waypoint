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


def _named(category: str, name: str, summary: Optional[str] = None, primary_type: Optional[str] = None) -> ScoredCandidate:
    sc = _place(category, primary_type, summary)
    sc.candidate.place.name = name
    return sc


def test_the_outdoor_sights_the_review_found(config):
    """From real stored pools: what their one-line summaries (or names) say."""
    akershus = _named("landmark", "Akershus Fortress", "Medieval castle in Oslo, Norway", "historical_landmark")
    suomenlinna = _named("landmark", "Suomenlinna", "Sea fortress by Helsinki, Finland", "historical_landmark")
    cemetery = _named("landmark", "Skogskyrkogården", "Cemetery in Stockholm, Sweden", "tourist_attraction")
    fire_walker = _named("landmark", "Fire Walker", "public art sculpture in South Africa", "public_art")
    konglen = _named("landmark", "Konglen", None, "public_art")  # no summary: its type says it
    battery = _named("landmark", "langlaagte stamp battery", None, "tourist_attraction")  # its name says it
    for sc in (akershus, suomenlinna, cemetery, fire_walker, konglen, battery):
        assert is_outdoor(sc, config), sc.place.name
    assert needs_daylight(suomenlinna, config) and needs_daylight(cemetery, config)  # grounds that go dark
    assert needs_daylight(akershus, config)  # "Medieval castle", but its name says fortress: grounds that close
    assert not needs_daylight(fire_walker, config)  # a sculpture is fine lit at night
    assert not needs_daylight(_named("landmark", "Hohenzollern", "Castle in Germany"), config)  # a castle alone isn't
    assert is_outdoor(_named("museum", "Skansen", "Open-air museum and zoo in Stockholm"), config)
    assert needs_daylight(_named("museum", "Skansen", "Open-air museum and zoo in Stockholm"), config)
    # indoors, whatever the words
    assert not is_outdoor(_named("museum", "Memorial Museum", "Memorial museum of the war"), config)
    assert not is_outdoor(_named("landmark", "Oscarshall", "Palace in Oslo, Norway"), config)
    assert not is_outdoor(_named("landmark", "Castle Hotel", "Hotel in a former castle", "visitor_center"), config)
