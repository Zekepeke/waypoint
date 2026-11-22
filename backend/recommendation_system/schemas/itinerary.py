"""The day-by-day plan: stored at trips/{tripId}/days/{YYYY-MM-DD}."""

from __future__ import annotations

from datetime import date
from typing import Literal, Optional

from pydantic import Field, model_validator

from recommendation_system.schemas.common import CamelModel, DayKind, LatLngOut
from recommendation_system.schemas.day_reasons import DayReason


class HourlyForecastPoint(CamelModel):
    time: str
    temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    precipitation_mm: Optional[float] = None  # forecast hours only
    condition: Optional[str] = None


class ActivityWeather(CamelModel):
    temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    precipitation_mm: Optional[float] = None  # forecast hours only
    condition: Optional[str] = None
    time: Optional[str] = None
    temperature_unit: str = "FAHRENHEIT"
    is_historical_average: bool = False
    hourly_forecast: list[HourlyForecastPoint] = Field(default_factory=list)


# Where a day's weather came from: Open-Meteo's forecast, what that date is typically like (the same dates in past
# years, from Open-Meteo's archive: app/services/weather.py), or a developer's override (DEV_WEATHER_OVERRIDES).
WeatherSource = Literal["forecast", "typical", "override"]


class DayWeather(CamelModel):
    max_temperature: Optional[float] = None
    min_temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    sunrise: Optional[str] = None
    sunset: Optional[str] = None
    condition: Optional[str] = None
    temperature_unit: str = "FAHRENHEIT"
    # Kept for the clients that read it: True exactly when source is "typical" (set from it).
    is_historical_average: bool = False
    hourly_forecast: list[HourlyForecastPoint] = Field(default_factory=list)
    # None only before validation: days stored before it existed read as "typical" when is_historical_average, else
    # "forecast".
    source: Optional[WeatherSource] = None
    precipitation_mm: Optional[float] = None  # the day's rain: forecast total, or the typical day's mean
    # Local hours (0-23) the forecast expects rain in (config weather.rainy_hour_*). Empty for typical days: an
    # average can't say when it will rain.
    rainy_hours: list[int] = Field(default_factory=list)
    # The day's highest chance of rain: the forecast's hourly maximum, or for a typical day the share of past years
    # it rained on that date.
    max_precipitation_chance: Optional[float] = None

    @model_validator(mode="after")
    def _source_and_flag_agree(self) -> "DayWeather":
        if self.source is None:
            self.source = "typical" if self.is_historical_average else "forecast"
        self.is_historical_average = self.source == "typical"
        return self


class WaypointWeather(CamelModel):
    name: Optional[str] = None
    location: LatLngOut
    temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    condition: Optional[str] = None
    time: Optional[str] = None


class TransitWeather(CamelModel):
    summary: Optional[str] = None
    condition: Optional[str] = None
    max_temperature: Optional[float] = None
    min_temperature: Optional[float] = None
    precipitation_likelihood: Optional[float] = None
    waypoints: list[WaypointWeather] = Field(default_factory=list)


# Who put a visit in the plan: the planner, a traveler (hand-added, a swap, the assistant, from the trip's own places)
# or a pinned item with a fixed time (an event). Set on the server only (edits.py), never taken from the client.
ActivitySource = Literal["planner", "user", "pinned"]


class Activity(CamelModel):
    place_id: Optional[str] = None  # None for a placeholder (e.g. "Lunch on the road")
    name: str
    category: str
    start_time: str  # "HH:MM"
    end_time: str
    is_meal: bool = False
    travel_minutes_from_previous: int = 0
    score: Optional[float] = None
    reasons: list[str] = Field(default_factory=list)
    location: Optional[LatLngOut] = None
    weather: Optional[ActivityWeather] = None
    image_url: Optional[str] = None
    rating: Optional[float] = None
    user_rating_count: int = 0
    must_visit: bool = False  # on the traveler's must-visit list: always kept in the plan
    # Visits stored before this field existed read as "planner" (the hand-added ones among them can't be told apart).
    source: ActivitySource = "planner"
    pinned_id: Optional[str] = None  # a pinned stop's item (trip.pinnedItems[].id); it has no place_id
    # What it costs one traveler (an estimate, budget/pricing.py) and why: "Free entry (OpenStreetMap)",
    # "Typical museum ticket in Spain". None on plans made before costs were estimated.
    estimated_cost_usd: Optional[float] = None
    cost_note: Optional[str] = None
    # A photo found for the card after planning, stored with the trip (POST /locations/place-photos), and whether
    # one was looked for at all (none found: the card shows a map without asking again).
    image_credit: Optional[str] = None
    image_credit_url: Optional[str] = None
    photo_checked: bool = False
    # What the place is and how to reach it, so the traveler needn't look it up elsewhere.
    types: list[str] = Field(default_factory=list)
    primary_type: Optional[str] = None
    address: Optional[str] = None
    website: Optional[str] = None
    phone: Optional[str] = None
    opening_hours: Optional[str] = None
    hours_source: Optional[str] = None  # "tomtom" when the hours came from TomTom; else OSM
    summary: Optional[str] = None
    about: Optional[str] = None
    wikipedia_url: Optional[str] = None


class SectionOut(CamelModel):
    """The part of a stop an explore day covers: a section of its search bubbles (scheduling/regions.py)."""

    bubbles: list[int] = Field(default_factory=list)  # bubble indices it covers, all or in part
    places: int = 0  # eligible places in it
    reach_km: float = 0.0  # from its center to its farthest edge


class Day(CamelModel):
    date: date
    day_index: int
    kind: DayKind
    stop_index: Optional[int] = None
    stop_name: str
    drive_minutes: int = 0
    activities: list[Activity] = Field(default_factory=list)
    # Explore days: the main event the day is built around (its section's best place), and that section.
    pillar_place_id: Optional[str] = None
    pillar_name: Optional[str] = None
    section: Optional[SectionOut] = None
    # Driving days: the stretch of the route covered, in km from the trip's start.
    route_from_km: Optional[float] = None
    route_to_km: Optional[float] = None
    overnight: Optional[str] = None  # the town the day ends in, when it ends out on the road
    overnight_location: Optional[LatLngOut] = None  # where that town's hotels are, for the map
    weather: Optional[DayWeather] = None
    transit_weather: Optional[TransitWeather] = None
    image_url: Optional[str] = None
    # Why the planner planned it this way (rain, sunset, typical weather): schemas/day_reasons.py. Empty on days
    # planned without weather, and on plans made before reasons existed.
    reasons: list[DayReason] = Field(default_factory=list)


class StopOut(CamelModel):
    index: int
    query: str
    name: str
    place_id: Optional[str] = None
    location: LatLngOut
    radius_km: float  # half-diagonal of the area searched around this stop
    bubbles: int = 0  # how many search bubbles covered it
    days: int = 0
    attractiveness: float = 0.0
    image_url: Optional[str] = None
    country_code: Optional[str] = None  # sets local prices (budget.price_index)


class LegOut(CamelModel):
    index: int
    from_stop: int
    to_stop: int
    distance_km: float
    duration_min: float
    transit_days: int
    mode: str = "road"  # destination trips: "flight" or "road" between destinations ("road" is a road trip's only mode)


class LocationOptionOut(CamelModel):
    place_id: str
    name: str
    description: str
    types: list[str] = Field(default_factory=list)


class LocationOptions(CamelModel):
    items: list[LocationOptionOut]
    # False for instant suggestions (?fast=true) while the full search is still running: asking again without
    # `fast` returns the full list as soon as it's in. Their placeIds are resolved through /locations/resolve.
    complete: bool = True
