"""A fake Open-Meteo archive (archive-api.open-meteo.com/v1/archive) for weather tests.

Like the real one with timezone=auto, it reports every date's times shifted by the zone's offset today
(`utc_offset_s`), not that date's own, so a test can check the service takes it back off."""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

import httpx

NEW_YORK_NOVEMBER_OFFSET_S = -5 * 3600  # EST, what the archive applies to every date when asked in November


def _shifted(day: date, utc_hhmm: str, utc_offset_s: int) -> str:
    """The time-of-day the archive reports for an instant at `utc_hhmm` UTC, on `day`."""
    hours, minutes = map(int, utc_hhmm.split(":"))
    local = datetime(day.year, day.month, day.day) + timedelta(hours=hours, minutes=minutes, seconds=utc_offset_s)
    return f"{day.isoformat()}T{local.hour:02d}:{local.minute:02d}"


def archive_answer(
    start: date, end: date, *, high: float = 84.0, low: float = 70.0, rain_mm: float = 0.0,
    sunrise_utc: str = "09:28", sunset_utc: str = "00:31", zone: str = "America/New_York",
    utc_offset_s: int = NEW_YORK_NOVEMBER_OFFSET_S, code: int = 2,
) -> dict[str, Any]:
    """One place's daily archive from start to end, every day the same. The defaults are New York in early July."""
    days = [start + timedelta(days=i) for i in range((end - start).days + 1)]
    return {
        "timezone": zone,
        "utc_offset_seconds": utc_offset_s,
        "daily": {
            "time": [d.isoformat() for d in days],
            "temperature_2m_max": [high] * len(days),
            "temperature_2m_min": [low] * len(days),
            "precipitation_sum": [rain_mm] * len(days),
            "weather_code": [code] * len(days),
            "sunrise": [_shifted(d, sunrise_utc, utc_offset_s) for d in days],
            "sunset": [_shifted(d, sunset_utc, utc_offset_s) for d in days],
        },
    }


def archive_response(request: httpx.Request, **kwargs: Any) -> httpx.Response:
    """An archive answer for every place the request asks about (a list for several, one object for one)."""
    params = request.url.params
    start, end = date.fromisoformat(params["start_date"]), date.fromisoformat(params["end_date"])
    count = len(params["latitude"].split(","))
    answers = [archive_answer(start, end, **kwargs) for _ in range(count)]
    return httpx.Response(200, json=answers if count > 1 else answers[0])
