from __future__ import annotations

import asyncio
from datetime import date, datetime, timezone
import logging
import math
import time
from typing import Any, Optional

import httpx

from recommendation_system.places.cache import TTLCache
from recommendation_system.places.http import shared_http
from recommendation_system.schemas import (
    Activity,
    ActivityWeather,
    Day,
    DayWeather,
    HourlyForecastPoint,
    LatLngOut,
    StopOut,
    TransitWeather,
    WaypointWeather,
)

logger = logging.getLogger(__name__)

# Open-Meteo: free, open-source weather API, no key. Free use is non-commercial, up to 10,000 calls/day.
FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
REAL_FORECAST_DAYS = 14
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


def _estimate_historical_averages(
    lat: float, lng: float, target_date: date
) -> tuple[DayWeather, dict[tuple[date, int], ActivityWeather]]:
    """Estimate monthly historical average daily & hourly weather based on location (lat/lng) and month."""
    abs_lat = min(abs(lat), 70.0)
    # Annual mean high temperature (°F): ~88°F near equator, ~40°F at high latitudes
    annual_mean_high = 88.0 - 0.68 * abs_lat
    # Seasonal swing (°F): minimal in tropics, larger in mid-latitudes
    seasonal_amplitude = min(28.0, max(3.0, (abs_lat - 10.0) * 0.62)) if abs_lat > 10.0 else 3.0

    # Peak summer is July (month 7) in Northern Hemisphere, January (month 1) in Southern Hemisphere
    peak_month = 7.0 if lat >= 0 else 1.0
    month_val = target_date.month + (target_date.day - 15.0) / 30.0
    seasonal_phase = math.cos(2.0 * math.pi * (month_val - peak_month) / 12.0)

    max_temp = round(annual_mean_high + seasonal_amplitude * seasonal_phase, 1)
    # Diurnal temperature range (~16-20°F)
    diurnal_range = 17.0
    min_temp = round(max_temp - diurnal_range, 1)

    # Monthly precipitation probability estimate based on latitude zone, longitude & season
    lon_mod = math.sin(math.radians(lng * 1.5)) * 6.0
    base_precip = 28.0 if abs_lat < 20.0 else (24.0 if abs_lat < 45.0 else 30.0)
    precip_prob = round(min(65.0, max(10.0, base_precip - 4.0 * seasonal_phase + lon_mod)), 0)

    if max_temp <= 34.0 and precip_prob >= 35.0:
        condition = "Snow Showers"
    elif precip_prob >= 45.0:
        condition = "Partly Cloudy"
    elif seasonal_phase > 0.25:
        condition = "Mostly Clear"
    else:
        condition = "Partly Cloudy"

    # Estimate sunrise/sunset based on latitude and season
    daylight_offset = (abs_lat / 60.0) * 1.5 * seasonal_phase
    sunrise_hour = 6.0 - daylight_offset
    sunset_hour = 18.5 + daylight_offset
    sr_h = int(max(4, min(8, sunrise_hour)))
    sr_m = int(round((sunrise_hour - int(sunrise_hour)) * 60)) % 60
    ss_h = int(max(16, min(21, sunset_hour)))
    ss_m = int(round((sunset_hour - int(sunset_hour)) * 60)) % 60

    hourly_map: dict[tuple[date, int], ActivityWeather] = {}
    hourly_points: list[HourlyForecastPoint] = []

    for hour in range(24):
        # Diurnal temperature curve: minimum around 05:00, maximum around 15:00
        temp_factor = 0.5 - 0.5 * math.cos(2.0 * math.pi * (hour - 5.0) / 24.0)
        hr_temp = round(min_temp + (max_temp - min_temp) * temp_factor, 1)
        hr_precip = round(min(80.0, max(5.0, precip_prob + (5.0 if 13 <= hour <= 18 else -3.0))), 0)
        hr_cond = condition if 7 <= hour <= 19 else ("Mostly Clear" if condition == "Clear" else condition)
        time_str = f"{hour:02d}:00"
        hourly_map[(target_date, hour)] = ActivityWeather(
            temperature=hr_temp,
            precipitation_likelihood=hr_precip,
            condition=hr_cond,
            time=time_str,
            temperature_unit="FAHRENHEIT",
            is_historical_average=True,
        )
        hourly_points.append(
            HourlyForecastPoint(
                time=time_str,
                temperature=hr_temp,
                precipitation_likelihood=hr_precip,
                condition=hr_cond,
            )
        )

    day_weather = DayWeather(
        max_temperature=max_temp,
        min_temperature=min_temp,
        precipitation_likelihood=precip_prob,
        sunrise=f"{target_date.isoformat()}T{sr_h:02d}:{sr_m:02d}",
        sunset=f"{target_date.isoformat()}T{ss_h:02d}:{ss_m:02d}",
        condition=condition,
        temperature_unit="FAHRENHEIT",
        is_historical_average=True,
        hourly_forecast=hourly_points,
    )
    return day_weather, hourly_map


def _match_activity_hourly(
    day_date: date,
    start_time: Optional[str],
    end_time: Optional[str],
    act_hourly: dict[tuple[date, int], ActivityWeather],
    is_historical: bool = False,
) -> Optional[ActivityWeather]:
    """Match an activity's planned time window against hourly weather for its location."""
    if not start_time:
        return None
    try:
        start_hour = int(start_time.split(":")[0])
    except Exception:
        return None

    end_hour = start_hour + 1
    if end_time:
        try:
            parsed_end = int(end_time.split(":")[0])
            end_Min = int(end_time.split(":")[1][:2]) if ":" in end_time else 0
            if parsed_end > start_hour or (parsed_end == start_hour and end_Min > 0):
                end_hour = parsed_end if end_Min > 0 else max(start_hour, parsed_end)
        except Exception:
            pass

    matched = act_hourly.get((day_date, start_hour))
    if matched is None:
        # Fallback to closest available hour on the same date if present
        same_day_hours = [h for (d, h) in act_hourly.keys() if d == day_date]
        if same_day_hours:
            closest_h = min(same_day_hours, key=lambda h: abs(h - start_hour))
            matched = act_hourly.get((day_date, closest_h))

    if matched is None:
        return None

    window_points: list[HourlyForecastPoint] = []
    for h in range(start_hour, min(24, max(start_hour + 1, end_hour + 1))):
        pt = act_hourly.get((day_date, h))
        if pt is not None:
            window_points.append(
                HourlyForecastPoint(
                    time=f"{h:02d}:00",
                    temperature=pt.temperature,
                    precipitation_likelihood=pt.precipitation_likelihood,
                    condition=pt.condition,
                )
            )

    return ActivityWeather(
        temperature=matched.temperature,
        precipitation_likelihood=matched.precipitation_likelihood,
        condition=matched.condition,
        time=start_time,
        temperature_unit=matched.temperature_unit,
        is_historical_average=is_historical or matched.is_historical_average,
        hourly_forecast=window_points,
    )


class WeatherUnavailable(Exception):
    """Open-Meteo couldn't be reached (connection failed or timed out)."""


BATCH_POINTS = 50  # places per Open-Meteo request (it caps a request's URL, not the count)

# Open-Meteo's free API answers 429 ("too many concurrent requests") or 503 ("overloaded") when busy. Asking again
# at once, or one place at a time, only adds to it: after such an answer it isn't asked for OPEN_METEO_BACKOFF_S
# (the plan shows what it has; weather fills in on a later read).
OPEN_METEO_BACKOFF_S = 60.0
_open_meteo_down_until = 0.0
# Forecasts answered, by point (2 dp, ~1 km) and request, shared across requests: reopening a trip, or the
# planner's background refresh, doesn't ask again. Forecasts change slowly; an hour is fresh enough.
FORECAST_CACHE_TTL_S = 3600.0
_forecasts: TTLCache[dict[str, Any]] = TTLCache(FORECAST_CACHE_TTL_S, max_items=5000)


def open_meteo_available() -> bool:
    return time.monotonic() >= _open_meteo_down_until


def _back_off(status: int) -> bool:
    """Remember an overloaded or rate-limited answer; True if it was one."""
    global _open_meteo_down_until
    if status == 429 or status >= 500:
        _open_meteo_down_until = time.monotonic() + OPEN_METEO_BACKOFF_S
        return True
    return False


def reset_weather_state() -> None:
    """Forget remembered forecasts and outages (tests)."""
    global _open_meteo_down_until
    _open_meteo_down_until = 0.0
    _forecasts.clear()


def _forecast_key(lat: float, lng: float, params: dict[str, Any]) -> tuple[Any, ...]:
    return (round(lat, 2), round(lng, 2), tuple(sorted((k, str(v)) for k, v in params.items())))


def _corridor(day: Day, stop_locs: dict[int, tuple[float, float]], primary: Optional[tuple[float, float]]
              ) -> tuple[list[tuple[float, float, str]], Optional[tuple[float, float]]]:
    """A driving day's corridor: the stop it arrives at and its visits (name each), and their midpoint (else the
    day's primary point)."""
    points: list[tuple[float, float, str]] = []
    if day.stop_index is not None and day.stop_index in stop_locs:
        dest = stop_locs[day.stop_index]
        points.append((dest[0], dest[1], day.stop_name or "Arrival Stop"))
    for act in day.activities:
        if act.location:
            points.append((act.location.lat, act.location.lng, act.name))
    if points:
        return points, (sum(p[0] for p in points) / len(points), sum(p[1] for p in points) / len(points))
    return points, primary


class WeatherService:
    """Daily and hourly forecasts from Open-Meteo (/v1/forecast), in Fahrenheit and local time,
    with automatic fallback to historical monthly averages for trips past the 2-week (14-day) mark."""

    def __init__(self, enabled: bool = True, client: Optional[httpx.AsyncClient] = None) -> None:
        self.enabled = enabled
        self._client = client

    def is_configured(self) -> bool:
        """Open-Meteo needs no key; weather can still be switched off (ENABLE_WEATHER=false)."""
        return self.enabled

    async def _forecast(self, latitude: float, longitude: float, params: dict[str, Any]) -> dict[str, Any]:
        key = _forecast_key(latitude, longitude, params)
        if (hit := _forecasts.get(key)) is not None:
            return hit
        if not open_meteo_available():
            return {}  # overloaded moments ago: don't add to it
        client = self._client or shared_http()  # the process's shared connections, never closed here
        try:
            res = await client.get(FORECAST_URL, params={
                "latitude": round(latitude, 4), "longitude": round(longitude, 4),
                "temperature_unit": "fahrenheit", "timezone": "auto", **params,
            })
            if res.status_code != 200:
                if not _back_off(res.status_code):
                    logger.warning("Open-Meteo forecast failed (%d): %s", res.status_code, res.text[:300])
                else:
                    logger.warning("Open-Meteo busy (%d); not asking for %.0fs", res.status_code, OPEN_METEO_BACKOFF_S)
                return {}
            data = res.json()
        except Exception as exc:
            logger.warning("Error fetching Open-Meteo forecast: %s", exc)
            return {}
        if isinstance(data, dict):
            _forecasts.put(key, data)
        return data

    async def lookup_daily_forecast(
        self, latitude: float, longitude: float, days: int = 10
    ) -> dict[date, DayWeather]:
        """Daily forecast (up to 16 days) for coordinates."""
        if not self.is_configured():
            return {}
        return _parse_daily(await self._forecast(latitude, longitude, _daily_params(days)))

    async def lookup_hourly_forecast(
        self, latitude: float, longitude: float, hours: int = 240
    ) -> dict[tuple[date, int], ActivityWeather]:
        """Hourly forecast (local hours) for coordinates, keyed by (date, hour)."""
        if not self.is_configured():
            return {}
        return _parse_hourly(await self._forecast(latitude, longitude, _hourly_params(hours)), hours)

    async def _forecast_many(self, points: list[tuple[float, float]], params: dict[str, Any]) -> Optional[list[dict[str, Any]]]:
        """One Open-Meteo request for many places (comma-separated coordinates; it answers with one forecast
        each, in order). None when the answer isn't that, so the caller falls back to one request per place.
        Raises WeatherUnavailable when Open-Meteo can't be reached: one request per place wouldn't do better."""
        cached = [_forecasts.get(_forecast_key(lat, lng, params)) for lat, lng in points]
        missing = [p for p, hit in zip(points, cached) if hit is None]
        if not missing:
            return [hit for hit in cached if hit is not None]
        if not open_meteo_available():
            raise WeatherUnavailable("Open-Meteo is busy; backing off")
        client = self._client or shared_http()
        try:
            res = await client.get(FORECAST_URL, params={
                "latitude": ",".join(str(round(lat, 4)) for lat, _ in missing),
                "longitude": ",".join(str(round(lng, 4)) for _, lng in missing),
                "temperature_unit": "fahrenheit", "timezone": "auto", **params,
            })
            if res.status_code != 200:
                if _back_off(res.status_code):  # overloaded: one request per place would only add to it
                    raise WeatherUnavailable(f"Open-Meteo busy ({res.status_code})")
                logger.warning("Open-Meteo batch forecast failed (%d): %s", res.status_code, res.text[:300])
                return None
            data = res.json()
        except httpx.TransportError as exc:
            raise WeatherUnavailable(repr(exc)) from exc
        except WeatherUnavailable:
            raise
        except Exception as exc:
            logger.warning("Error fetching Open-Meteo batch forecast: %r", exc)
            return None
        if len(missing) == 1 and isinstance(data, dict):
            data = [data]
        if not (isinstance(data, list) and len(data) == len(missing) and all(isinstance(d, dict) for d in data)):
            return None
        fetched = iter(data)
        answers: list[dict[str, Any]] = []
        for (lat, lng), hit in zip(points, cached):
            if hit is None:
                hit = next(fetched)
                _forecasts.put(_forecast_key(lat, lng, params), hit)
            answers.append(hit)
        return answers

    async def enrich_days(
        self,
        days: list[Day],
        stops: Optional[list[StopOut]] = None,
        is_road_trip: bool = False,
        today: Optional[date] = None,
    ) -> list[Day]:
        """Enrich trip days with daily, hourly activity, and transit weather.
        Uses real Open-Meteo forecasts within 14 days of today, and switches to estimated historical
        averages based on location and month for dates past the 2-week (14-day) mark."""
        if not days:
            return days

        if not self.is_configured():
            logger.info("WeatherService disabled; skipping weather enrichment.")
            return days

        today = today or datetime.now(timezone.utc).date()

        # Determine forecast horizon needed for days in the real forecast window (0..14 days)
        real_deltas = [
            (day.date - today).days
            for day in days
            if 0 <= (day.date - today).days <= REAL_FORECAST_DAYS
        ]
        max_real_delta = max(real_deltas) if real_deltas else 0
        forecast_days_param = 10 if max_real_delta <= 9 else min(MAX_FORECAST_DAYS, max_real_delta + 2)
        forecast_hours_param = forecast_days_param * 24

        # Cache lookups by rounded coordinates to prevent redundant network requests
        daily_cache: dict[tuple[float, float], dict[date, DayWeather]] = {}
        hourly_cache: dict[tuple[float, float], dict[tuple[date, int], ActivityWeather]] = {}

        async def get_daily(lat: float, lng: float) -> dict[date, DayWeather]:
            key = (round(lat, 2), round(lng, 2))
            if key not in daily_cache:
                daily_cache[key] = await self.lookup_daily_forecast(lat, lng, days=forecast_days_param)
            return daily_cache[key]

        async def get_hourly(lat: float, lng: float) -> dict[tuple[date, int], ActivityWeather]:
            key = (round(lat, 2), round(lng, 2))
            if key not in hourly_cache:
                hourly_cache[key] = await self.lookup_hourly_forecast(lat, lng, hours=forecast_hours_param)
            return hourly_cache[key]

        # Stop location lookup map
        stop_locs: dict[int, tuple[float, float]] = {}
        if stops:
            for s in stops:
                if s.location:
                    stop_locs[s.index] = (s.location.lat, s.location.lng)

        # Prefetch real forecasts for days within the 14-day window
        daily_points: dict[tuple[float, float], tuple[float, float]] = {}
        hourly_points: dict[tuple[float, float], tuple[float, float]] = {}
        for day in days:
            if not 0 <= (day.date - today).days <= REAL_FORECAST_DAYS:
                continue
            primary = stop_locs.get(day.stop_index) if day.stop_index is not None else None
            primary = primary or next(((a.location.lat, a.location.lng) for a in day.activities if a.location),
                                      None) or next(iter(stop_locs.values()), None)
            if primary is None:
                continue
            daily_points.setdefault((round(primary[0], 2), round(primary[1], 2)), primary)
            hourly_points.setdefault((round(primary[0], 2), round(primary[1], 2)), primary)
            for act in day.activities:
                if act.location:
                    point = (act.location.lat, act.location.lng)
                    hourly_points.setdefault((round(point[0], 2), round(point[1], 2)), point)
            if is_road_trip and day.kind == "transit":
                # The driving corridor's points too, so they come in the same batched calls instead of one by one.
                corridor, mid = _corridor(day, stop_locs, primary)
                for point in [*(c[:2] for c in corridor[:3]), *([mid] if mid else [])]:
                    daily_points.setdefault((round(point[0], 2), round(point[1], 2)), point)

        async def prefetch(points: dict[tuple[float, float], tuple[float, float]], params: dict[str, Any],
                           store: Any) -> None:
            keys = list(points)
            for i in range(0, len(keys), BATCH_POINTS):
                chunk = keys[i:i + BATCH_POINTS]
                answers = await self._forecast_many([points[k] for k in chunk], params)
                for key, data in zip(chunk, answers or []):
                    store(key, data)

        open_meteo_unreachable = False
        if daily_points or hourly_points:
            try:
                await asyncio.gather(
                    prefetch(daily_points, _daily_params(forecast_days_param),
                             lambda key, data: daily_cache.__setitem__(key, _parse_daily(data))),
                    prefetch(hourly_points, _hourly_params(forecast_hours_param),
                             lambda key, data: hourly_cache.__setitem__(key, _parse_hourly(data, forecast_hours_param))),
                )
            except WeatherUnavailable as exc:
                logger.warning("Open-Meteo unavailable, real forecast skipped for now: %s", exc)
                open_meteo_unreachable = True

        for day in days:
            delta = (day.date - today).days
            if delta < 0:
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

            # Case A: Beyond the 2-week (14-day) real forecast window -> use estimated historical averages
            if delta > REAL_FORECAST_DAYS:
                if primary_lat is not None and primary_lng is not None:
                    hist_day, hist_hourly = _estimate_historical_averages(primary_lat, primary_lng, day.date)
                    day.weather = hist_day
                else:
                    hist_hourly = {}

                for act in day.activities:
                    act_lat = act.location.lat if act.location else primary_lat
                    act_lng = act.location.lng if act.location else primary_lng
                    if act_lat is None or act_lng is None:
                        continue
                    _, act_hist_hourly = _estimate_historical_averages(act_lat, act_lng, day.date)
                    act.weather = _match_activity_hourly(
                        day.date, act.start_time, act.end_time, act_hist_hourly, is_historical=True
                    )

                if is_road_trip and day.kind == "transit" and primary_lat is not None and primary_lng is not None:
                    corridor_points: list[tuple[float, float, str]] = []
                    if day.stop_index is not None and day.stop_index in stop_locs:
                        dest_pt = stop_locs[day.stop_index]
                        corridor_points.append((dest_pt[0], dest_pt[1], day.stop_name or "Arrival Stop"))
                    for act in day.activities:
                        if act.location:
                            corridor_points.append((act.location.lat, act.location.lng, act.name))

                    mid_lat = sum(p[0] for p in corridor_points) / len(corridor_points) if corridor_points else primary_lat
                    mid_lng = sum(p[1] for p in corridor_points) / len(corridor_points) if corridor_points else primary_lng
                    mid_w, _ = _estimate_historical_averages(mid_lat, mid_lng, day.date)

                    transit_waypoints: list[WaypointWeather] = []
                    for pt_lat, pt_lng, pt_name in corridor_points[:3]:
                        pt_w, _ = _estimate_historical_averages(pt_lat, pt_lng, day.date)
                        transit_waypoints.append(
                            WaypointWeather(
                                name=pt_name,
                                location=LatLngOut(lat=round(pt_lat, 4), lng=round(pt_lng, 4)),
                                temperature=pt_w.max_temperature,
                                precipitation_likelihood=pt_w.precipitation_likelihood,
                                condition=pt_w.condition,
                            )
                        )
                    day.transit_weather = TransitWeather(
                        summary=f"Historical corridor average: {mid_w.condition or 'Clear'}",
                        condition=mid_w.condition,
                        max_temperature=mid_w.max_temperature,
                        min_temperature=mid_w.min_temperature,
                        precipitation_likelihood=mid_w.precipitation_likelihood,
                        waypoints=transit_waypoints,
                    )
                continue

            # Case B: Within the 14-day real forecast window (0 <= delta <= 14)
            if open_meteo_unreachable:
                continue

            # 1. Fetch daily weather for primary location
            daily_forecast: dict[date, DayWeather] = {}
            if primary_lat is not None and primary_lng is not None:
                daily_forecast = await get_daily(primary_lat, primary_lng)
                if day.date in daily_forecast:
                    day.weather = daily_forecast[day.date].model_copy()

            # 2. Hourly weather for the day and its activities
            hourly_forecast: dict[tuple[date, int], ActivityWeather] = {}
            if primary_lat is not None and primary_lng is not None:
                hourly_forecast = await get_hourly(primary_lat, primary_lng)
                if day.weather is not None:
                    day_hours = sorted(h for (d, h) in hourly_forecast.keys() if d == day.date)
                    day.weather.hourly_forecast = [
                        HourlyForecastPoint(
                            time=f"{h:02d}:00",
                            temperature=hourly_forecast[(day.date, h)].temperature,
                            precipitation_likelihood=hourly_forecast[(day.date, h)].precipitation_likelihood,
                            condition=hourly_forecast[(day.date, h)].condition,
                        )
                        for h in day_hours
                    ]

            for act in day.activities:
                act_lat = act.location.lat if act.location else primary_lat
                act_lng = act.location.lng if act.location else primary_lng

                act_hourly = hourly_forecast
                if act_lat is not None and act_lng is not None and (
                    round(act_lat, 2), round(act_lng, 2)
                ) != (round(primary_lat or 0.0, 2), round(primary_lng or 0.0, 2)):
                    act_hourly = await get_hourly(act_lat, act_lng)

                matched_act_weather = _match_activity_hourly(
                    day.date, act.start_time, act.end_time, act_hourly, is_historical=False
                )
                if matched_act_weather is not None:
                    act.weather = matched_act_weather

            # 3. For road trips: transit weather along paths on driving days
            if is_road_trip and day.kind == "transit":
                primary_pt = (primary_lat, primary_lng) if primary_lat is not None and primary_lng is not None else None
                corridor_points, mid = _corridor(day, stop_locs, primary_pt)
                mid_lat, mid_lng = mid if mid else (None, None)

                if mid_lat is not None and mid_lng is not None:
                    mid_daily = await get_daily(mid_lat, mid_lng)
                    mid_weather = mid_daily.get(day.date)

                    transit_waypoints = []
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


def _daily_params(days: int) -> dict[str, Any]:
    return {
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,weather_code,sunrise,sunset",
        "forecast_days": min(max(days, 1), MAX_FORECAST_DAYS),
    }


def _hourly_params(hours: int) -> dict[str, Any]:
    return {"hourly": "temperature_2m,precipitation_probability,weather_code",
            "forecast_days": min(MAX_FORECAST_DAYS, max(1, -(-hours // 24)))}


def _parse_daily(data: dict[str, Any]) -> dict[date, DayWeather]:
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


def _parse_hourly(data: dict[str, Any], hours: int) -> dict[tuple[date, int], ActivityWeather]:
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

