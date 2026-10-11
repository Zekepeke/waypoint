from __future__ import annotations

from datetime import date, datetime, timezone
import logging
from typing import Any, Optional

import httpx

from recommendation_system.schemas import (
    Activity,
    ActivityWeather,
    Day,
    DayWeather,
    LatLngOut,
    StopOut,
    TransitWeather,
    WaypointWeather,
)

logger = logging.getLogger(__name__)

# Open-Meteo: free, open-source weather API, no key. Free use is non-commercial, up to 10,000 calls/day.
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
MAX_FORECAST_DAYS = 16

# WMO weather interpretation codes (what Open-Meteo returns) -> short descriptions.
WMO_CONDITIONS: dict[int, str] = {
    0: "Clear", 1: "Mostly Clear", 2: "Partly Cloudy", 3: "Cloudy",
    45: "Fog", 48: "Freezing Fog",
    51: "Light Drizzle", 53: "Drizzle", 55: "Heavy Drizzle", 56: "Freezing Drizzle", 57: "Freezing Drizzle",
    61: "Light Rain", 63: "Rain", 65: "Heavy Rain", 66: "Freezing Rain", 67: "Freezing Rain",
    71: "Light Snow", 73: "Snow", 75: "Heavy Snow", 77: "Snow Grains",
    80: "Light Showers", 81: "Showers", 82: "Heavy Showers", 85: "Snow Showers", 86: "Heavy Snow Showers",
    95: "Thunderstorm", 96: "Thunderstorm with Hail", 99: "Thunderstorm with Hail",
}


def _condition(code: Any) -> Optional[str]:
    return WMO_CONDITIONS.get(int(code)) if isinstance(code, (int, float)) else None


def _number(values: list[Any], i: int) -> Optional[float]:
    value = values[i] if i < len(values) else None
    return round(float(value), 1) if isinstance(value, (int, float)) else None


def _local_time(value: Any) -> Optional[datetime]:
    """Open-Meteo times are local to the place ("2026-06-15T05:15") with timezone=auto."""
    if not isinstance(value, str):
        return None
    try:
        return datetime.fromisoformat(value)
    except ValueError:
        return None


class WeatherService:
    """Daily and hourly forecasts from Open-Meteo (/v1/forecast), in Fahrenheit and local time."""

    def __init__(self, enabled: bool = True, client: Optional[httpx.AsyncClient] = None) -> None:
        self.enabled = enabled
        self._client = client

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        return httpx.AsyncClient(timeout=10.0)

    def is_configured(self) -> bool:
        """Open-Meteo needs no key; weather can still be switched off (ENABLE_WEATHER=false)."""
        return self.enabled

    async def _forecast(self, latitude: float, longitude: float, params: dict[str, Any]) -> dict[str, Any]:
        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.get(FORECAST_URL, params={
                "latitude": round(latitude, 4), "longitude": round(longitude, 4),
                "temperature_unit": "fahrenheit", "timezone": "auto", **params,
            })
            if res.status_code != 200:
                logger.warning("Open-Meteo forecast failed (%d): %s", res.status_code, res.text[:300])
                return {}
            return res.json()
        except Exception as exc:
            logger.warning("Error fetching Open-Meteo forecast: %s", exc)
            return {}
        finally:
            if should_close:
                await client.aclose()

    async def lookup_daily_forecast(
        self, latitude: float, longitude: float, days: int = 10
    ) -> dict[date, DayWeather]:
        """Daily forecast (up to 16 days) for coordinates."""
        if not self.is_configured():
            return {}
        data = await self._forecast(latitude, longitude, {
            "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset",
            "forecast_days": min(max(days, 1), MAX_FORECAST_DAYS),
        })
        daily = data.get("daily") or {}
        out: dict[date, DayWeather] = {}
        for i, day_str in enumerate(daily.get("time") or []):
            try:
                day = date.fromisoformat(day_str)
            except (TypeError, ValueError):
                continue
            sunrise, sunset = (daily.get("sunrise") or [None] * (i + 1))[i], (daily.get("sunset") or [None] * (i + 1))[i]
            out[day] = DayWeather(
                max_temperature=_number(daily.get("temperature_2m_max") or [], i),
                min_temperature=_number(daily.get("temperature_2m_min") or [], i),
                precipitation_likelihood=_number(daily.get("precipitation_probability_max") or [], i),
                sunrise=sunrise if isinstance(sunrise, str) else None,
                sunset=sunset if isinstance(sunset, str) else None,
                condition=_condition((daily.get("weather_code") or [None] * (i + 1))[i]),
                temperature_unit="FAHRENHEIT",
            )
        return out

    async def lookup_hourly_forecast(
        self, latitude: float, longitude: float, hours: int = 240
    ) -> dict[tuple[date, int], ActivityWeather]:
        """Hourly forecast (local hours) for coordinates, keyed by (date, hour)."""
        if not self.is_configured():
            return {}
        days = min(MAX_FORECAST_DAYS, max(1, -(-hours // 24)))
        data = await self._forecast(latitude, longitude, {
            "hourly": "temperature_2m,precipitation_probability,weather_code",
            "forecast_days": days,
        })
        hourly = data.get("hourly") or {}
        out: dict[tuple[date, int], ActivityWeather] = {}
        for i, value in enumerate((hourly.get("time") or [])[:hours]):
            moment = _local_time(value)
            if moment is None:
                continue
            out[(moment.date(), moment.hour)] = ActivityWeather(
                temperature=_number(hourly.get("temperature_2m") or [], i),
                precipitation_likelihood=_number(hourly.get("precipitation_probability") or [], i),
                condition=_condition((hourly.get("weather_code") or [None] * (i + 1))[i]),
                time=f"{moment.hour:02d}:00",
                temperature_unit="FAHRENHEIT",
            )
        return out

    async def enrich_days(
        self,
        days: list[Day],
        stops: Optional[list[StopOut]] = None,
        is_road_trip: bool = False,
        today: Optional[date] = None,
    ) -> list[Day]:
        """Enrich trip days within 10 days of today with daily, hourly activity, and transit weather."""
        if not days:
            return days

        if not self.is_configured():
            logger.info("WeatherService disabled; skipping weather enrichment.")
            return days

        today = today or datetime.now(timezone.utc).date()

        # Cache lookups by rounded coordinates to prevent redundant network requests
        daily_cache: dict[tuple[float, float], dict[date, DayWeather]] = {}
        hourly_cache: dict[tuple[float, float], dict[tuple[date, int], ActivityWeather]] = {}

        async def get_daily(lat: float, lng: float) -> dict[date, DayWeather]:
            key = (round(lat, 2), round(lng, 2))
            if key not in daily_cache:
                daily_cache[key] = await self.lookup_daily_forecast(lat, lng, days=10)
            return daily_cache[key]

        async def get_hourly(lat: float, lng: float) -> dict[tuple[date, int], ActivityWeather]:
            key = (round(lat, 2), round(lng, 2))
            if key not in hourly_cache:
                hourly_cache[key] = await self.lookup_hourly_forecast(lat, lng, hours=240)
            return hourly_cache[key]

        # Stop location lookup map
        stop_locs: dict[int, tuple[float, float]] = {}
        if stops:
            for s in stops:
                if s.location:
                    stop_locs[s.index] = (s.location.lat, s.location.lng)

        for day in days:
            delta = (day.date - today).days
            # Check 10-day window: 0 <= delta <= 10
            if not (0 <= delta <= 10):
                continue

            # Determine primary coordinates for the day
            primary_lat: Optional[float] = None
            primary_lng: Optional[float] = None

            if day.stop_index is not None and day.stop_index in stop_locs:
                primary_lat, primary_lng = stop_locs[day.stop_index]
            else:
                for act in day.activities:
                    if act.location:
                        primary_lat, primary_lng = act.location.lat, act.location.lng
                        break

            # If still None but stops exist, fallback to first available stop
            if (primary_lat is None or primary_lng is None) and stop_locs:
                primary_lat, primary_lng = next(iter(stop_locs.values()))

            # 1. Fetch daily weather for primary location
            daily_forecast: dict[date, DayWeather] = {}
            if primary_lat is not None and primary_lng is not None:
                daily_forecast = await get_daily(primary_lat, primary_lng)
                if day.date in daily_forecast:
                    day.weather = daily_forecast[day.date].model_copy()

            # 2. Hourly weather for activities
            hourly_forecast: dict[tuple[date, int], ActivityWeather] = {}
            if primary_lat is not None and primary_lng is not None:
                hourly_forecast = await get_hourly(primary_lat, primary_lng)

            for act in day.activities:
                act_lat = act.location.lat if act.location else primary_lat
                act_lng = act.location.lng if act.location else primary_lng

                act_hourly = hourly_forecast
                if act_lat is not None and act_lng is not None and (
                    round(act_lat, 2), round(act_lng, 2)
                ) != (round(primary_lat or 0.0, 2), round(primary_lng or 0.0, 2)):
                    act_hourly = await get_hourly(act_lat, act_lng)

                # Match by hour from start_time "HH:MM"
                if act.start_time:
                    try:
                        act_hour = int(act.start_time.split(":")[0])
                        matched = act_hourly.get((day.date, act_hour))
                        if matched:
                            act.weather = ActivityWeather(
                                temperature=matched.temperature,
                                precipitation_likelihood=matched.precipitation_likelihood,
                                condition=matched.condition,
                                time=act.start_time,
                                temperature_unit=matched.temperature_unit,
                            )
                    except Exception as parse_err:
                        logger.debug("Failed matching activity start_time %s: %s", act.start_time, parse_err)

            # 3. For road trips: transit weather along paths on driving days
            if is_road_trip and day.kind == "transit":
                # Find corridor coordinates: origin, destination, and intermediate activity stops
                corridor_points: list[tuple[float, float, str]] = []

                if day.stop_index is not None and day.stop_index in stop_locs:
                    dest_pt = stop_locs[day.stop_index]
                    corridor_points.append((dest_pt[0], dest_pt[1], day.stop_name or "Arrival Stop"))

                for act in day.activities:
                    if act.location:
                        corridor_points.append((act.location.lat, act.location.lng, act.name))

                # Midpoint calculation
                mid_lat: Optional[float] = None
                mid_lng: Optional[float] = None
                if corridor_points:
                    mid_lat = sum(p[0] for p in corridor_points) / len(corridor_points)
                    mid_lng = sum(p[1] for p in corridor_points) / len(corridor_points)
                elif primary_lat is not None and primary_lng is not None:
                    mid_lat, mid_lng = primary_lat, primary_lng

                if mid_lat is not None and mid_lng is not None:
                    mid_daily = await get_daily(mid_lat, mid_lng)
                    mid_weather = mid_daily.get(day.date)

                    transit_waypoints: list[WaypointWeather] = []
                    # Add corridor waypoints (up to 3 sample points along the route)
                    for pt_lat, pt_lng, pt_name in corridor_points[:3]:
                        pt_daily = await get_daily(pt_lat, pt_lng)
                        pt_w = pt_daily.get(day.date)
                        transit_waypoints.append(
                            WaypointWeather(
                                name=pt_name,
                                location=LatLngOut(lat=round(pt_lat, 4), lng=round(pt_lng, 4)),
                                temperature=pt_w.max_temperature if pt_w else None,
                                precipitation_likelihood=pt_w.precipitation_likelihood if pt_w else None,
                                condition=pt_w.condition if pt_w else None,
                            )
                        )

                    day.transit_weather = TransitWeather(
                        summary=f"Driving corridor conditions: {mid_weather.condition if mid_weather and mid_weather.condition else 'Clear'}",
                        condition=mid_weather.condition if mid_weather else None,
                        max_temperature=mid_weather.max_temperature if mid_weather else None,
                        min_temperature=mid_weather.min_temperature if mid_weather else None,
                        precipitation_likelihood=mid_weather.precipitation_likelihood if mid_weather else None,
                        waypoints=transit_waypoints,
                    )

        return days
