"""A trip's weather, from Open-Meteo (free, no key).

Days in the forecast's range (today and the next MAX_FORECAST_DAYS - 1) get the forecast: the day's high, low and
chance of rain, its hours, and each visit's hour. Days past it get what that date is typically like: the same dates
(TYPICAL_WINDOW_DAYS either side) in the last TYPICAL_YEARS years, from Open-Meteo's archive. Its chance of rain is
the share of those days with at least RAIN_DAY_MM. Typical days are cached by place and calendar day, in memory and
in Firestore (weatherNormals/{key}, like the events cache), since past weather never changes. If a source can't be
reached, those days get no weather; nothing is raised to the traveler.
"""

from __future__ import annotations

import asyncio
from collections import Counter
import json
from datetime import date, datetime, timedelta, timezone
import logging
import math
import os
import time
from typing import Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import httpx
from google.cloud.firestore import Client as FirestoreClient

from recommendation_system.config import get_recommender_config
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
ARCHIVE_URL = "https://archive-api.open-meteo.com/v1/archive"
# The forecast covers today and the 15 days after it (forecast_days=16, Open-Meteo's most).
MAX_FORECAST_DAYS = 16

# Typical days: the same dates, this many days either side, in the last TYPICAL_YEARS years (7 x 5 = 35 days).
TYPICAL_YEARS = 5
TYPICAL_WINDOW_DAYS = 3
RAIN_DAY_MM = 1.0  # a day with at least this much rain counts as a rainy one
# The archive is filled in a few days behind: a past year is only used once its whole window is this far back.
ARCHIVE_LAG_DAYS = 7
TYPICAL_CACHE = "weatherNormals"
TYPICAL_CACHE_DAYS = 30  # a new year's data changes the average a little; past weather itself never changes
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


def in_forecast_range(day: date, today: date) -> bool:
    return 0 <= (day - today).days < MAX_FORECAST_DAYS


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
                    precipitation_mm=pt.precipitation_mm,
                    condition=pt.condition,
                )
            )

    return ActivityWeather(
        temperature=matched.temperature,
        precipitation_likelihood=matched.precipitation_likelihood,
        precipitation_mm=matched.precipitation_mm,
        condition=matched.condition,
        time=start_time,
        temperature_unit=matched.temperature_unit,
        is_historical_average=is_historical or matched.is_historical_average,
        hourly_forecast=window_points,
    )


def _hours_of(day: Day) -> dict[tuple[date, int], ActivityWeather]:
    """A typical day's hourly curve, keyed like a forecast's hours, for matching visits to it."""
    out: dict[tuple[date, int], ActivityWeather] = {}
    for point in day.weather.hourly_forecast if day.weather else []:
        try:
            hour = int(point.time.split(":")[0])
        except (ValueError, AttributeError):
            continue
        out[(day.date, hour)] = ActivityWeather(
            temperature=point.temperature, precipitation_likelihood=point.precipitation_likelihood,
            condition=point.condition, time=point.time, is_historical_average=True)
    return out


# ---- typical days (Open-Meteo's archive) -----------------------------------------------------------------------

Point = tuple[float, float]  # rounded to 2 dp (~1 km): what typical weather is cached by


def _point(lat: float, lng: float) -> Point:
    return round(lat, 2), round(lng, 2)


def _month_day(d: date) -> str:
    return d.strftime("%m-%d")


def _years_back(d: date, years: int) -> date:
    try:
        return d.replace(year=d.year - years)
    except ValueError:  # Feb 29 in a year without one
        return d.replace(year=d.year - years, day=28)


def _sample_years(dates: list[date], today: date) -> list[int]:
    """How many years back each sample year is: the TYPICAL_YEARS most recent whose window the archive already has."""
    latest = max(dates)
    usable = [k for k in range(1, TYPICAL_YEARS + 3)
              if _years_back(latest, k) + timedelta(days=TYPICAL_WINDOW_DAYS) <= today - timedelta(days=ARCHIVE_LAG_DAYS)]
    return usable[:TYPICAL_YEARS]


def _utc_minutes(value: Any, utc_offset_s: int) -> Optional[int]:
    """An archive time as minutes after midnight UTC. With timezone=auto the archive shifts every date by the zone's
    offset today (not that date's), so taking that offset off again gives the true instant."""
    moment = _local_time(value)
    if moment is None:
        return None
    utc = moment - timedelta(seconds=utc_offset_s)
    return utc.hour * 60 + utc.minute


def _typical_stats(samples: list[dict[str, Any]], zone: str) -> Optional[dict[str, Any]]:
    """What one calendar day is typically like at a place, from its samples (one per past day)."""
    highs = [s["high"] for s in samples if s.get("high") is not None]
    lows = [s["low"] for s in samples if s.get("low") is not None]
    rain = [s["mm"] for s in samples if s.get("mm") is not None]
    if not highs or not lows:
        return None
    codes = [s["code"] for s in samples if s.get("code") is not None]
    return {
        "zone": zone,
        "samples": len(samples),
        "high": round(sum(highs) / len(highs), 1),
        "low": round(sum(lows) / len(lows), 1),
        "mm": round(sum(rain) / len(rain), 1) if rain else None,
        "chance": round(100.0 * sum(1 for mm in rain if mm >= RAIN_DAY_MM) / len(rain)) if rain else None,
        "code": Counter(codes).most_common(1)[0][0] if codes else None,
        "sunriseUtc": [s["sunrise"] for s in samples if s.get("sunrise") is not None],
        "sunsetUtc": [s["sunset"] for s in samples if s.get("sunset") is not None],
    }


def _local_clock(utc_minutes: list[int], zone: str, day: date) -> Optional[str]:
    """The average of the samples' UTC times of day, as local time on `day` (that date's own offset, DST included)."""
    if not utc_minutes:
        return None
    try:
        tz = ZoneInfo(zone)
    except (ZoneInfoNotFoundError, ValueError):
        return None
    offset = tz.utcoffset(datetime(day.year, day.month, day.day, 12))
    shift = int(offset.total_seconds() // 60) if offset is not None else 0
    local = [(m + shift) % (24 * 60) for m in utc_minutes]
    mean = round(sum(local) / len(local))
    return f"{day.isoformat()}T{mean // 60:02d}:{mean % 60:02d}"


def _typical_condition(stats: dict[str, Any]) -> str:
    named = _condition(stats.get("code"))
    if named:
        return named
    chance = stats.get("chance") or 0
    if stats["high"] <= 34.0 and chance >= 35:
        return "Snow Showers"
    return "Partly Cloudy" if chance >= 35 else "Mostly Clear"


def typical_day_weather(stats: dict[str, Any], day: date) -> DayWeather:
    """A typical day as DayWeather: means, the chance of rain, sunrise and sunset on that date, and an hourly curve
    (coolest around 05:00, warmest around 15:00) for the day's hours and its visits."""
    high, low = stats["high"], stats["low"]
    chance = stats.get("chance")
    condition = _typical_condition(stats)
    hourly = []
    for hour in range(24):
        warmth = 0.5 - 0.5 * math.cos(2.0 * math.pi * (hour - 5.0) / 24.0)
        hourly.append(HourlyForecastPoint(time=f"{hour:02d}:00", temperature=round(low + (high - low) * warmth, 1),
                                          precipitation_likelihood=chance, condition=condition))
    return DayWeather(
        source="typical",
        max_temperature=high,
        min_temperature=low,
        precipitation_likelihood=chance,
        max_precipitation_chance=chance,
        precipitation_mm=stats.get("mm"),
        sunrise=_local_clock(stats.get("sunriseUtc") or [], stats["zone"], day),
        sunset=_local_clock(stats.get("sunsetUtc") or [], stats["zone"], day),
        condition=condition,
        temperature_unit="FAHRENHEIT",
        hourly_forecast=hourly,
    )


def _typical_key(point: Point, month_day: str) -> str:
    return f"{point[0]:.2f}_{point[1]:.2f}_{month_day}"


_typicals: TTLCache[dict[str, Any]] = TTLCache(TYPICAL_CACHE_DAYS * 86400.0, max_items=5000)


# ---- developer overrides (DEV_WEATHER_OVERRIDES) ---------------------------------------------------------------

_override_files: dict[str, tuple[float, dict[date, dict[str, Any]]]] = {}  # path -> (mtime, overrides as read)
_warned_production = False


def dev_overrides_path(path: str) -> Optional[str]:
    """The overrides file to use: none in production (VERCEL_ENV=production), where setting one is logged once."""
    global _warned_production
    if not path:
        return None
    if os.environ.get("VERCEL_ENV") == "production":
        if not _warned_production:
            logger.error("DEV_WEATHER_OVERRIDES is set in production: ignored, real weather is used")
            _warned_production = True
        return None
    return path


def read_overrides(path: Optional[str]) -> dict[date, dict[str, Any]]:
    """The file's overrides by date, read again whenever it changes (so a demo can edit it without a restart).
    A file that can't be read or parsed counts as none, with a warning."""
    if not path:
        return {}
    try:
        mtime = os.path.getmtime(path)
        cached = _override_files.get(path)
        if cached is not None and cached[0] == mtime:
            return cached[1]
        with open(path, encoding="utf-8") as fh:
            raw = json.load(fh)
        found = {date.fromisoformat(k): v for k, v in raw.items() if isinstance(v, dict)}
    except (OSError, ValueError, AttributeError) as exc:
        logger.warning("DEV_WEATHER_OVERRIDES %s couldn't be read: %r", path, exc)
        return {}
    _override_files[path] = (mtime, found)
    return found


def overridden(base: Optional[DayWeather], day: date, override: dict[str, Any]) -> DayWeather:
    """The day's weather with the override laid over it (what it doesn't set stays as it was), as source "override":
    the planner treats it exactly like a forecast. Its rainy hours are rainy in the hourly curve too."""
    weather = base.model_copy(deep=True) if base is not None else DayWeather()
    chance = override.get("precipitationChance")
    rainy = sorted({int(h) for h in override.get("rainyHours") or [] if 0 <= int(h) <= 23})
    updates: dict[str, Any] = {"source": "override", "is_historical_average": False, "rainy_hours": rainy}
    if chance is not None:
        updates.update(precipitation_likelihood=float(chance), max_precipitation_chance=float(chance))
    for key, field in (("precipitationMm", "precipitation_mm"), ("high", "max_temperature"),
                       ("low", "min_temperature"), ("condition", "condition")):
        if override.get(key) is not None:
            updates[field] = override[key]
    if chance is not None and chance >= 50 and "condition" not in override:
        updates["condition"] = "Rain"
    for key in ("sunrise", "sunset"):
        if override.get(key):
            updates[key] = f"{day.isoformat()}T{override[key]}"
    weather = weather.model_copy(update=updates)
    hourly = {p.time: p for p in weather.hourly_forecast}
    for hour in rainy:
        label = f"{hour:02d}:00"
        point = hourly.get(label) or HourlyForecastPoint(time=label)
        hourly[label] = point.model_copy(update={"precipitation_likelihood": float(chance or 100), "condition": "Rain"})
    weather.hourly_forecast = sorted(hourly.values(), key=lambda p: p.time)
    return weather


def _described(exc: BaseException) -> str:
    """The exception's type and message for a log line: a timeout's message is empty, so its type says what happened."""
    message = str(exc)
    return f"{type(exc).__name__}: {message}" if message else type(exc).__name__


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
    """Forget remembered forecasts, typical days and outages (tests)."""
    global _open_meteo_down_until
    _open_meteo_down_until = 0.0
    _forecasts.clear()
    _typicals.clear()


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


def _primary_point(day: Day, stop_locs: dict[int, tuple[float, float]]) -> Optional[tuple[float, float]]:
    """Where a day's own weather is for: its stop, else its first visit, else the trip's first stop."""
    if day.stop_index is not None and day.stop_index in stop_locs:
        return stop_locs[day.stop_index]
    first = next(((a.location.lat, a.location.lng) for a in day.activities if a.location), None)
    return first or next(iter(stop_locs.values()), None)


class WeatherService:
    """Daily and hourly forecasts from Open-Meteo (/v1/forecast), in Fahrenheit and local time, and typical days
    from its archive past the forecast's range."""

    def __init__(self, enabled: bool = True, client: Optional[httpx.AsyncClient] = None,
                 db: Optional[FirestoreClient] = None, overrides_path: Optional[str] = None) -> None:
        self.enabled = enabled
        self._client = client
        self._db = db  # the typical days' cache (weatherNormals); None keeps them in memory only
        self._overrides_path = overrides_path  # DEV_WEATHER_OVERRIDES, already refused in production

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
            logger.warning("Error fetching Open-Meteo forecast: %s", _described(exc))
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
            logger.warning("Error fetching Open-Meteo batch forecast: %s", _described(exc))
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

    # -- typical days --

    def _read_typicals(self, keys: list[str], now: datetime) -> dict[str, dict[str, Any]]:
        if self._db is None or not keys:
            return {}
        try:
            refs = [self._db.collection(TYPICAL_CACHE).document(k) for k in keys]
            found: dict[str, dict[str, Any]] = {}
            for snap in self._db.get_all(refs):
                data = snap.to_dict() if snap.exists else None
                fetched = (data or {}).get("fetchedAt")
                if data and isinstance(fetched, datetime) and now - fetched <= timedelta(days=TYPICAL_CACHE_DAYS):
                    found[snap.id] = data.get("stats") or {}
            return {k: v for k, v in found.items() if v}
        except Exception as exc:  # the cache only saves requests
            logger.warning("Reading cached typical weather failed: %r", exc)
            return {}

    def _store_typicals(self, stats: dict[str, dict[str, Any]], now: datetime) -> None:
        if self._db is None or not stats:
            return
        try:
            batch = self._db.batch()
            for key, value in stats.items():
                batch.set(self._db.collection(TYPICAL_CACHE).document(key), {"stats": value, "fetchedAt": now})
            batch.commit()
        except Exception as exc:
            logger.warning("Caching typical weather failed: %r", exc)

    async def _archive_year(self, points: list[Point], start: date, end: date) -> Optional[list[dict[str, Any]]]:
        """One archive request: daily weather from `start` to `end` at every point, one answer each, in order."""
        client = self._client or shared_http()
        try:
            res = await client.get(ARCHIVE_URL, params={
                "latitude": ",".join(f"{p[0]:.2f}" for p in points),
                "longitude": ",".join(f"{p[1]:.2f}" for p in points),
                "start_date": start.isoformat(), "end_date": end.isoformat(),
                "daily": "temperature_2m_max,temperature_2m_min,precipitation_sum,weather_code,sunrise,sunset",
                "temperature_unit": "fahrenheit", "timezone": "auto",
            })
            if res.status_code != 200:
                logger.warning("Open-Meteo archive failed (%d): %s", res.status_code, res.text[:300])
                return None
            data = res.json()
        except Exception as exc:
            logger.warning("Error fetching the Open-Meteo archive: %s", _described(exc))
            return None
        if isinstance(data, dict):
            data = [data]
        if not (isinstance(data, list) and len(data) == len(points) and all(isinstance(d, dict) for d in data)):
            return None
        return data

    async def typical_days(self, points: list[Point], dates: list[date], today: date
                           ) -> dict[tuple[Point, date], DayWeather]:
        """What each date is typically like at each point. Cached by point and calendar day; what's missing is asked
        for in one archive request per sample year, for every point and date at once. Places or dates it couldn't get
        are left out."""
        if not points or not dates:
            return {}
        now = datetime.now(timezone.utc)
        wanted = {(p, _month_day(d)) for p in points for d in dates}
        stats: dict[tuple[Point, str], dict[str, Any]] = {}
        for key in wanted:
            if (hit := _typicals.get(_typical_key(*key))) is not None:
                stats[key] = hit
        missing = [key for key in wanted if key not in stats]
        if missing:
            stored = await asyncio.to_thread(self._read_typicals, [_typical_key(*k) for k in missing], now)
            for key in missing:
                if (hit := stored.get(_typical_key(*key))) is not None:
                    stats[key] = hit
                    _typicals.put(_typical_key(*key), hit)
        missing = sorted(key for key in wanted if key not in stats)
        if missing:
            fetched = await self._fetch_typicals(sorted({p for p, _ in missing}), dates, today,
                                                 {md for _, md in missing})
            for key in missing:
                if key in fetched:
                    stats[key] = fetched[key]
                    _typicals.put(_typical_key(*key), fetched[key])
            await asyncio.to_thread(self._store_typicals,
                                    {_typical_key(*k): fetched[k] for k in missing if k in fetched}, now)
        return {(p, d): typical_day_weather(stats[(p, _month_day(d))], d)
                for p in points for d in dates if (p, _month_day(d)) in stats}

    async def _fetch_typicals(self, points: list[Point], dates: list[date], today: date, month_days: set[str]
                              ) -> dict[tuple[Point, str], dict[str, Any]]:
        targets = [d for d in dates if _month_day(d) in month_days]
        years = _sample_years(targets, today)
        if not years:
            return {}
        samples: dict[tuple[Point, str], list[dict[str, Any]]] = {}
        zones: dict[Point, str] = {}
        for i in range(0, len(points), BATCH_POINTS):
            batch = points[i:i + BATCH_POINTS]
            answers = await asyncio.gather(*(
                self._archive_year(batch, _years_back(min(targets), k) - timedelta(days=TYPICAL_WINDOW_DAYS),
                                   _years_back(max(targets), k) + timedelta(days=TYPICAL_WINDOW_DAYS))
                for k in years))
            if any(a is None for a in answers):
                continue  # a year missing would skew the average: these places get no typical weather
            for k, answer in zip(years, answers):
                for point, data in zip(batch, answer or []):
                    daily = data.get("daily") or {}
                    offset = int(data.get("utc_offset_seconds") or 0)
                    if isinstance(data.get("timezone"), str):
                        zones[point] = data["timezone"]
                    by_day = {value: i for i, value in enumerate(daily.get("time") or [])}
                    for target in targets:
                        center = _years_back(target, k)
                        for shift in range(-TYPICAL_WINDOW_DAYS, TYPICAL_WINDOW_DAYS + 1):
                            j = by_day.get((center + timedelta(days=shift)).isoformat())
                            if j is None:
                                continue
                            samples.setdefault((point, _month_day(target)), []).append({
                                "high": _number(daily.get("temperature_2m_max") or [], j),
                                "low": _number(daily.get("temperature_2m_min") or [], j),
                                "mm": _number(daily.get("precipitation_sum") or [], j),
                                "code": (daily.get("weather_code") or [None] * (j + 1))[j],
                                "sunrise": _utc_minutes((daily.get("sunrise") or [None] * (j + 1))[j], offset),
                                "sunset": _utc_minutes((daily.get("sunset") or [None] * (j + 1))[j], offset),
                            })
        out: dict[tuple[Point, str], dict[str, Any]] = {}
        for (point, md), found in samples.items():
            if point in zones and (made := _typical_stats(found, zones[point])) is not None:
                out[(point, md)] = made
        return out

    async def weather_by_stop(self, stops: list[StopOut], dates: list[date], today: date
                              ) -> dict[int, dict[date, DayWeather]]:
        """Each stop's weather on every date (the forecast in its range, a typical day past it), for planning: what
        a stay day there would show. Stops or dates it couldn't get are left out."""
        if not self.is_configured() or not stops or not dates:
            return {}
        days = [Day(date=d, day_index=i, kind="explore", stop_index=s.index, stop_name=s.name)
                for s in stops for i, d in enumerate(dates)]
        await self.enrich_days(days, stops=stops, today=today)
        out: dict[int, dict[date, DayWeather]] = {}
        for day in days:
            if day.weather is not None and day.stop_index is not None:
                out.setdefault(day.stop_index, {})[day.date] = day.weather
        return out

    async def enrich_days(
        self,
        days: list[Day],
        stops: Optional[list[StopOut]] = None,
        is_road_trip: bool = False,
        today: Optional[date] = None,
    ) -> list[Day]:
        """Enrich trip days with daily, hourly activity, and transit weather: the forecast for days in its range,
        and a typical day past it. A day stored as typical gets the forecast once its date is in range."""
        if not days:
            return days

        if not self.is_configured():
            logger.info("WeatherService disabled; skipping weather enrichment.")
            return days

        today = today or datetime.now(timezone.utc).date()

        # Determine forecast horizon needed for days in the forecast's range
        real_deltas = [(day.date - today).days for day in days if in_forecast_range(day.date, today)]
        max_real_delta = max(real_deltas) if real_deltas else 0
        forecast_days_param = 10 if max_real_delta <= 9 else MAX_FORECAST_DAYS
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

        # Prefetch real forecasts for days in range, and collect where typical days are wanted
        daily_points: dict[tuple[float, float], tuple[float, float]] = {}
        hourly_points: dict[tuple[float, float], tuple[float, float]] = {}
        typical_points: set[Point] = set()
        typical_dates: set[date] = set()
        for day in days:
            if (day.date - today).days < 0:
                continue
            primary = _primary_point(day, stop_locs)
            if primary is None:
                continue
            if not in_forecast_range(day.date, today):
                typical_points.add(_point(*primary))
                typical_dates.add(day.date)
                if is_road_trip and day.kind == "transit":
                    corridor, mid = _corridor(day, stop_locs, primary)
                    typical_points.update(_point(*p) for p in [*(c[:2] for c in corridor[:3]), *([mid] if mid else [])])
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

        async def forecasts() -> bool:
            if not (daily_points or hourly_points):
                return True
            try:
                await asyncio.gather(
                    prefetch(daily_points, _daily_params(forecast_days_param),
                             lambda key, data: daily_cache.__setitem__(key, _parse_daily(data))),
                    prefetch(hourly_points, _hourly_params(forecast_hours_param),
                             lambda key, data: hourly_cache.__setitem__(key, _parse_hourly(data, forecast_hours_param))),
                )
            except WeatherUnavailable as exc:
                logger.warning("Open-Meteo unavailable, real forecast skipped for now: %s", _described(exc))
                return False
            return True

        async def typicals() -> dict[tuple[Point, date], DayWeather]:
            try:
                return await self.typical_days(sorted(typical_points), sorted(typical_dates), today)
            except Exception as exc:  # no typical weather this time: those days are shown without it
                logger.warning("Typical weather failed: %s", _described(exc))
                return {}

        reachable, typical = await asyncio.gather(forecasts(), typicals())
        open_meteo_unreachable = not reachable

        for day in days:
            if (day.date - today).days < 0:
                continue
            primary = _primary_point(day, stop_locs)
            primary_lat, primary_lng = primary if primary else (None, None)

            # Case A: past the forecast's range: what the date is typically like there
            if not in_forecast_range(day.date, today):
                if primary is None:
                    continue
                found = typical.get((_point(*primary), day.date))
                if found is None:
                    continue
                day.weather = found
                hours = _hours_of(day)
                for act in day.activities:
                    matched = _match_activity_hourly(day.date, act.start_time, act.end_time, hours, is_historical=True)
                    if matched is not None:
                        act.weather = matched
                if is_road_trip and day.kind == "transit":
                    corridor_points, mid = _corridor(day, stop_locs, primary)
                    mid_w = typical.get((_point(*mid), day.date)) if mid else None
                    waypoints = []
                    for pt_lat, pt_lng, pt_name in corridor_points[:3]:
                        pt_w = typical.get((_point(pt_lat, pt_lng), day.date))
                        waypoints.append(WaypointWeather(
                            name=pt_name, location=LatLngOut(lat=round(pt_lat, 4), lng=round(pt_lng, 4)),
                            temperature=pt_w.max_temperature if pt_w else None,
                            precipitation_likelihood=pt_w.precipitation_likelihood if pt_w else None,
                            condition=pt_w.condition if pt_w else None))
                    if mid_w is not None:
                        day.transit_weather = TransitWeather(
                            summary=f"Typical along the drive: {mid_w.condition or 'Clear'}",
                            condition=mid_w.condition, max_temperature=mid_w.max_temperature,
                            min_temperature=mid_w.min_temperature,
                            precipitation_likelihood=mid_w.precipitation_likelihood, waypoints=waypoints)
                continue

            # Case B: in the forecast's range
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
                    points = [hourly_forecast[(day.date, h)] for h in day_hours]
                    day.weather.hourly_forecast = [
                        HourlyForecastPoint(
                            time=f"{h:02d}:00",
                            temperature=p.temperature,
                            precipitation_likelihood=p.precipitation_likelihood,
                            precipitation_mm=p.precipitation_mm,
                            condition=p.condition,
                        )
                        for h, p in zip(day_hours, points)
                    ]
                    rules = get_recommender_config().weather  # what counts as a rainy hour
                    day.weather.rainy_hours = [
                        h for h, p in zip(day_hours, points)
                        if (p.precipitation_likelihood or 0) >= rules.rainy_hour_chance
                        and (p.precipitation_mm or 0) >= rules.rainy_hour_mm
                    ]
                    chances = [p.precipitation_likelihood for p in points if p.precipitation_likelihood is not None]
                    if chances:
                        day.weather.max_precipitation_chance = max(chances)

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

        self._apply_overrides(days, today)
        return days

    def _apply_overrides(self, days: list[Day], today: date) -> None:
        """Developer overrides (DEV_WEATHER_OVERRIDES) over the days they name, at any distance; visits on them take
        their hour from the overridden curve."""
        overrides = read_overrides(self._overrides_path)
        for day in days:
            override = overrides.get(day.date)
            if override is None or (day.date - today).days < 0:
                continue
            day.weather = overridden(day.weather, day.date, override)
            hours = {(day.date, int(p.time[:2])): ActivityWeather(
                temperature=p.temperature, precipitation_likelihood=p.precipitation_likelihood,
                precipitation_mm=p.precipitation_mm, condition=p.condition, time=p.time)
                for p in day.weather.hourly_forecast}
            for act in day.activities:
                matched = _match_activity_hourly(day.date, act.start_time, act.end_time, hours)
                if matched is not None:
                    act.weather = matched


def _daily_params(days: int) -> dict[str, Any]:
    return {
        "daily": "temperature_2m_max,temperature_2m_min,precipitation_probability_max,precipitation_sum,"
                 "weather_code,sunrise,sunset",
        "forecast_days": min(max(days, 1), MAX_FORECAST_DAYS),
    }


def _hourly_params(hours: int) -> dict[str, Any]:
    return {"hourly": "temperature_2m,precipitation_probability,precipitation,weather_code",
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
        chance = _number(daily.get("precipitation_probability_max") or [], i)
        out[day] = DayWeather(
            source="forecast",
            max_temperature=_number(daily.get("temperature_2m_max") or [], i),
            min_temperature=_number(daily.get("temperature_2m_min") or [], i),
            precipitation_likelihood=chance,
            max_precipitation_chance=chance,
            precipitation_mm=_number(daily.get("precipitation_sum") or [], i),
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
            precipitation_mm=_number(hourly.get("precipitation") or [], i),
            condition=_condition((hourly.get("weather_code") or [None] * (i + 1))[i]),
            time=f"{moment.hour:02d}:00",
            temperature_unit="FAHRENHEIT",
        )
    return out
