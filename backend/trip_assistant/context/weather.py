"""A day's weather: the forecast stored with the plan, else asked of Open-Meteo (free, no key), else why there's
none. The planner stores forecasts at generation and refreshes them when the plan page loads."""

from __future__ import annotations

from datetime import date
from typing import Optional

from app.services.weather import WeatherService
from recommendation_system.schemas import DayWeather
from trip_assistant.context.anchors import day_center
from trip_assistant.context.snapshot import TripSnapshot
from trip_assistant.context.views import Facts, activity_weather_view, compact, day_weather_view

FORECAST_DAYS = 16  # Open-Meteo's forecast range
# Categories that are mostly outdoors: a rainy forecast is worth mentioning for these.
OUTDOOR = frozenset({"park", "nature", "beach", "viewpoint", "plaza", "adventure"})
RAIN_LIKELY_PCT = 60


async def forecasts_for(snapshot: TripSnapshot, service: Optional[WeatherService], today: date) -> dict[date, DayWeather]:
    """Open-Meteo's forecast for the trip's days that have no weather stored (one lookup, around the first such
    day's center), for checking a change against the weather. Empty when none are in forecast range."""
    missing = [d for d in snapshot.days if d.weather is None and 0 <= (d.date - today).days < FORECAST_DAYS]
    if not missing or service is None or not service.is_configured():
        return {}
    center = day_center(snapshot, missing[0])
    if center is None:
        return {}
    forecast = await service.lookup_daily_forecast(center.lat, center.lng, days=FORECAST_DAYS)
    return {d.date: forecast[d.date] for d in missing if d.date in forecast}


async def weather_for_day(
    snapshot: TripSnapshot, number: int, service: Optional[WeatherService], today: date
) -> Facts:
    day = snapshot.day(number)
    if day is None:
        return {"found": False, "note": f"This trip has no day {number}; it has days {snapshot.day_numbers}."}
    facts: Facts = {"day": number, "date": day.date.isoformat(), "place": day.stop_name}
    weather = day.weather
    source = "stored with the plan"
    if weather is None and service is not None and service.is_configured():
        days_out = (day.date - today).days
        center = day_center(snapshot, day)
        if 0 <= days_out < FORECAST_DAYS and center is not None:
            forecast = await service.lookup_daily_forecast(center.lat, center.lng, days=FORECAST_DAYS)
            weather = forecast.get(day.date)
            source = "Open-Meteo forecast"
    if weather is None:
        days_out = (day.date - today).days
        if days_out < 0:
            note = "That day has passed and no weather was saved for it."
        elif days_out >= FORECAST_DAYS:
            note = f"No forecast yet: day {number} is {days_out} days away (forecasts cover {FORECAST_DAYS} days)."
        else:
            note = "No weather is available for that day right now."
        return {**facts, "found": False, "note": note}
    activities = [
        view for a in day.activities
        if (view := activity_weather_view(a.name, a.start_time, a.weather)) is not None
    ]
    return compact({
        **facts,
        "found": True,
        "source": source,
        "weather": day_weather_view(weather),
        "by_activity": activities,
    })
