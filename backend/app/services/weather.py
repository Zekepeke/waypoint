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

GOOGLE_WEATHER_BASE_URL = "https://weather.googleapis.com"
FORECAST_DAYS_LOOKUP_URL = f"{GOOGLE_WEATHER_BASE_URL}/v1/forecast/days:lookup"
FORECAST_HOURS_LOOKUP_URL = f"{GOOGLE_WEATHER_BASE_URL}/v1/forecast/hours:lookup"


def _parse_date(item: dict[str, Any]) -> Optional[date]:
    d = item.get("displayDate")
    if isinstance(d, dict) and "year" in d and "month" in d and "day" in d:
        try:
            return date(int(d["year"]), int(d["month"]), int(d["day"]))
        except Exception:
            pass
    if isinstance(d, str):
        try:
            return date.fromisoformat(d.split("T")[0])
        except Exception:
            pass
    interval = item.get("interval")
    if isinstance(interval, dict):
        start = interval.get("startTime")
        if isinstance(start, str):
            try:
                return date.fromisoformat(start.split("T")[0])
            except Exception:
                pass
    return None


def _parse_temp(val: Any) -> Optional[float]:
    if isinstance(val, (int, float)):
        return round(float(val), 1)
    if isinstance(val, dict):
        deg = val.get("degrees")
        if isinstance(deg, (int, float)):
            return round(float(deg), 1)
    return None


def _parse_precip(item: dict[str, Any]) -> Optional[float]:
    # daytimeForecast.precipitation.probability.percent
    df = item.get("daytimeForecast")
    if isinstance(df, dict):
        prob = df.get("precipitation", {}).get("probability", {})
        if isinstance(prob, dict) and "percent" in prob:
            return round(float(prob["percent"]), 1)
        if isinstance(prob, (int, float)):
            return round(float(prob), 1)
        if "precipitationProbability" in df and isinstance(df["precipitationProbability"], (int, float)):
            return round(float(df["precipitationProbability"]), 1)

    precip = item.get("precipitation")
    if isinstance(precip, dict):
        prob = precip.get("probability")
        if isinstance(prob, dict) and "percent" in prob:
            return round(float(prob["percent"]), 1)
        if isinstance(prob, (int, float)):
            return round(float(prob), 1)
        if "percent" in precip and isinstance(precip["percent"], (int, float)):
            return round(float(precip["percent"]), 1)

    if "precipitationLikelihood" in item and isinstance(item["precipitationLikelihood"], (int, float)):
        return round(float(item["precipitationLikelihood"]), 1)

    return None


def _parse_sun_event(val: Any) -> Optional[str]:
    if isinstance(val, str) and val.strip():
        return val.strip()
    return None


def _parse_condition(item: dict[str, Any]) -> Optional[str]:
    for key in ("weatherCondition", "daytimeForecast"):
        sub = item.get(key)
        if isinstance(sub, dict):
            wc = sub.get("weatherCondition") if key == "daytimeForecast" else sub
            if isinstance(wc, dict):
                desc = wc.get("description")
                if isinstance(desc, dict) and "text" in desc and desc["text"]:
                    return str(desc["text"]).strip()
                if isinstance(desc, str) and desc.strip():
                    return desc.strip()
                if "type" in wc and isinstance(wc["type"], str) and wc["type"]:
                    return wc["type"].replace("_", " ").title()
    cond = item.get("condition")
    if isinstance(cond, str) and cond.strip():
        return cond.strip()
    return None


def _parse_hour_time(item: dict[str, Any]) -> tuple[Optional[date], Optional[int], Optional[str]]:
    ts_str = item.get("displayDateTime")
    if not ts_str and isinstance(item.get("interval"), dict):
        ts_str = item["interval"].get("startTime")

    if not isinstance(ts_str, str):
        return None, None, None

    try:
        clean_ts = ts_str.replace("Z", "+00:00")
        dt = datetime.fromisoformat(clean_ts)
        return dt.date(), dt.hour, f"{dt.hour:02d}:00"
    except Exception:
        parts = ts_str.split("T")
        if len(parts) == 2:
            try:
                d = date.fromisoformat(parts[0])
                h = int(parts[1].split(":")[0])
                return d, h, f"{h:02d}:00"
            except Exception:
                pass
    return None, None, None


class WeatherService:
    """Service wrapping Google Weather API (/v1/forecast/days:lookup and /v1/forecast/hours:lookup)."""

    def __init__(self, api_key: str, client: Optional[httpx.AsyncClient] = None) -> None:
        self.api_key = api_key
        self._client = client

    async def _get_client(self) -> httpx.AsyncClient:
        if self._client is not None:
            return self._client
        return httpx.AsyncClient(timeout=10.0)

    def is_configured(self) -> bool:
        """Return True if an API key is provided."""
        return bool(self.api_key and self.api_key.strip())

    async def lookup_daily_forecast(
        self, latitude: float, longitude: float, days: int = 10
    ) -> dict[date, DayWeather]:
        """Fetch up to 10-day daily forecast for coordinates via /v1/forecast/days:lookup."""
        if not self.is_configured():
            return {}

        params: dict[str, str | int | float] = {
            "key": self.api_key,
            "location.latitude": latitude,
            "location.longitude": longitude,
            "days": min(max(days, 1), 10),
            "unitsSystem": "IMPERIAL",
        }

        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.get(FORECAST_DAYS_LOOKUP_URL, params=params)
            if res.status_code != 200:
                logger.warning(
                    "Google Weather days:lookup failed (%d): %s",
                    res.status_code,
                    res.text,
                )
                return {}

            data = res.json()
            out: dict[date, DayWeather] = {}
            for item in data.get("forecastDays", []):
                item_date = _parse_date(item)
                if not item_date:
                    continue

                max_t = _parse_temp(item.get("maxTemperature"))
                min_t = _parse_temp(item.get("minTemperature"))
                precip = _parse_precip(item)

                sun_events = item.get("sunEvents", {})
                sunrise = _parse_sun_event(sun_events.get("sunriseTime"))
                sunset = _parse_sun_event(sun_events.get("sunsetTime"))
                cond = _parse_condition(item)

                out[item_date] = DayWeather(
                    max_temperature=max_t,
                    min_temperature=min_t,
                    precipitation_likelihood=precip,
                    sunrise=sunrise,
                    sunset=sunset,
                    condition=cond,
                    temperature_unit="FAHRENHEIT",
                )
            return out
        except Exception as exc:
            logger.warning("Error fetching Google Weather daily forecast: %s", exc)
            return {}
        finally:
            if should_close:
                await client.aclose()

    async def lookup_hourly_forecast(
        self, latitude: float, longitude: float, hours: int = 240
    ) -> dict[tuple[date, int], ActivityWeather]:
        """Fetch hourly forecast up to 240 hours via /v1/forecast/hours:lookup."""
        if not self.is_configured():
            return {}

        params: dict[str, str | int | float] = {
            "key": self.api_key,
            "location.latitude": latitude,
            "location.longitude": longitude,
            "hours": min(max(hours, 1), 240),
            "unitsSystem": "IMPERIAL",
        }

        client = await self._get_client()
        should_close = self._client is None
        try:
            res = await client.get(FORECAST_HOURS_LOOKUP_URL, params=params)
            if res.status_code != 200:
                logger.warning(
                    "Google Weather hours:lookup failed (%d): %s",
                    res.status_code,
                    res.text,
                )
                return {}

            data = res.json()
            out: dict[tuple[date, int], ActivityWeather] = {}
            for item in data.get("forecastHours", []):
                d, h, time_str = _parse_hour_time(item)
                if d is None or h is None:
                    continue

                temp = _parse_temp(item.get("temperature"))
                precip = _parse_precip(item)
                cond = _parse_condition(item)

                out[(d, h)] = ActivityWeather(
                    temperature=temp,
                    precipitation_likelihood=precip,
                    condition=cond,
                    time=time_str,
                    temperature_unit="FAHRENHEIT",
                )
            return out
        except Exception as exc:
            logger.warning("Error fetching Google Weather hourly forecast: %s", exc)
            return {}
        finally:
            if should_close:
                await client.aclose()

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
            logger.info("WeatherService: GOOGLE_MAPS_API_KEY not configured; skipping weather enrichment.")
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
