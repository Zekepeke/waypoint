"""A day's weather: stored with the plan, else a live Open-Meteo forecast, else a plain reason why not."""

import asyncio
from datetime import date

from app.services.weather import WeatherService
from recommendation_system.schemas.itinerary import DayWeather
from trip_assistant.context.snapshot import build_snapshot
from trip_assistant.context.weather import weather_for_day
from trip_assistant.tests import trip_fixtures as fx


class _Forecast(WeatherService):
    def __init__(self) -> None:
        super().__init__(enabled=True)
        self.asked: list[tuple[float, float]] = []

    async def lookup_daily_forecast(self, latitude: float, longitude: float, days: int = 10) -> dict[date, DayWeather]:
        self.asked.append((latitude, longitude))
        return {date(2026, 11, 3): DayWeather(condition="Sunny", max_temperature=61.2, min_temperature=48.0)}


def _snap():  # type: ignore[no-untyped-def]
    return build_snapshot(fx.trip(), fx.days(), fx.latest())


def test_stored_weather_is_used_without_asking() -> None:
    service = _Forecast()
    facts = asyncio.run(weather_for_day(_snap(), 1, service, today=date(2026, 10, 30)))
    assert facts["found"] is True and facts["source"] == "stored with the plan"
    assert facts["weather"]["condition"] == "Light rain"  # type: ignore[index]
    assert service.asked == []


def test_missing_weather_is_forecast_live_at_the_days_stop() -> None:
    service = _Forecast()
    facts = asyncio.run(weather_for_day(_snap(), 2, service, today=date(2026, 10, 30)))
    assert facts["source"] == "Open-Meteo forecast"
    assert facts["weather"] == {"condition": "Sunny", "high_f": 61, "low_f": 48}
    assert service.asked == [fx.PARIS]


def test_too_far_ahead_or_past_says_why() -> None:
    far = asyncio.run(weather_for_day(_snap(), 2, _Forecast(), today=date(2026, 9, 1)))
    assert far["found"] is False and "63 days away" in str(far["note"])
    past = asyncio.run(weather_for_day(_snap(), 2, _Forecast(), today=date(2026, 12, 1)))
    assert "has passed" in str(past["note"])
    missing_day = asyncio.run(weather_for_day(_snap(), 7, _Forecast(), today=date(2026, 10, 30)))
    assert "no day 7" in str(missing_day["note"])
