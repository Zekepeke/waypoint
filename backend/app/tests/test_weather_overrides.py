"""DEV_WEATHER_OVERRIDES: weather by date from a file, for tests and demos. Laid over the real weather as source
"override" (any date, even past the forecast), planned around exactly like a forecast, and never used in production."""

from __future__ import annotations

import asyncio
import json
import logging
import os
from datetime import date, datetime, timedelta, timezone
from pathlib import Path

import httpx
import pytest

from app.config import Settings
from app.dependencies import get_weather_service
from app.services import weather as weather_module
from app.services.weather import WeatherService, dev_overrides_path
from app.tests.weather_fakes import archive_response
from recommendation_system import engine
from recommendation_system.config import get_recommender_config
from recommendation_system.domain import SearchPool
from recommendation_system.schemas import Activity, Day, LatLngOut, StopOut
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import make_request

TODAY = date(2026, 10, 1)  # the Barcelona trip below (Nov 2-6) is past the forecast: typical days, then overridden
BARCELONA = StopOut(index=0, query="Barcelona", name="Barcelona", location=LatLngOut(lat=41.39, lng=2.17), radius_km=10.0)


def _archive_only() -> httpx.AsyncClient:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "archive-api.open-meteo.com"  # nothing here is in the forecast's range
        return archive_response(request, zone="Europe/Madrid", utc_offset_s=3600, sunset_utc="16:30")
    return httpx.AsyncClient(transport=httpx.MockTransport(handler))


def _write(path: Path, overrides: dict[str, dict[str, object]]) -> str:
    path.write_text(json.dumps(overrides))
    return str(path)


@pytest.fixture(autouse=True)
def _fresh(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("VERCEL_ENV", raising=False)
    monkeypatch.setattr(weather_module, "_warned_production", False)
    weather_module._override_files.clear()


def test_ignored_in_production_and_logged_once(monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture,
                                              tmp_path: Path) -> None:
    path = _write(tmp_path / ".dev-weather.json", {"2026-11-03": {"precipitationChance": 90}})
    assert dev_overrides_path(path) == path
    monkeypatch.setenv("VERCEL_ENV", "production")
    with caplog.at_level(logging.ERROR):
        assert dev_overrides_path(path) is None
        assert dev_overrides_path(path) is None
        service = get_weather_service(Settings(dev_weather_overrides=path), db=None)  # type: ignore[arg-type]
    assert service._overrides_path is None
    assert [r.message for r in caplog.records].count(
        "DEV_WEATHER_OVERRIDES is set in production: ignored, real weather is used") == 1
    assert dev_overrides_path("") is None


@pytest.mark.anyio
async def test_an_override_lays_over_a_typical_day_past_the_forecast(tmp_path: Path) -> None:
    path = _write(tmp_path / ".dev-weather.json",
                  {"2026-11-03": {"precipitationChance": 90, "rainyHours": [10, 11, 12], "sunset": "16:45"}})
    async with _archive_only() as client:
        service = WeatherService(client=client, overrides_path=path)
        days = [Day(date=date(2026, 11, d), day_index=d, kind="explore", stop_index=0, stop_name="Barcelona",
                    activities=[Activity(name="Park", category="park", start_time="11:00", end_time="12:00",
                                         location=LatLngOut(lat=41.41, lng=2.15))]) for d in (2, 3)]
        await service.enrich_days(days, stops=[BARCELONA], today=TODAY)

    plain, rainy = days
    assert plain.weather is not None and plain.weather.source == "typical"
    w = rainy.weather
    assert w is not None and w.source == "override" and w.is_historical_average is False
    assert (w.max_precipitation_chance, w.rainy_hours, w.sunset, w.condition) == (90, [10, 11, 12], "2026-11-03T16:45", "Rain")
    assert w.max_temperature == plain.weather.max_temperature  # what it doesn't set is the real weather's
    visit = rainy.activities[0].weather
    assert visit is not None and visit.condition == "Rain" and not visit.is_historical_average


def test_an_edited_file_is_read_again_and_a_broken_one_is_none(tmp_path: Path) -> None:
    path = tmp_path / ".dev-weather.json"
    _write(path, {"2026-11-03": {"precipitationChance": 90}})
    assert weather_module.read_overrides(str(path))[date(2026, 11, 3)]["precipitationChance"] == 90
    _write(path, {"2026-11-04": {"sunset": "16:45"}})
    later = datetime.now().timestamp() + 5
    os.utime(path, (later, later))
    assert list(weather_module.read_overrides(str(path))) == [date(2026, 11, 4)]
    path.write_text("{not json")
    os.utime(path, (later + 5, later + 5))
    assert weather_module.read_overrides(str(path)) == {}
    assert weather_module.read_overrides(str(tmp_path / "missing.json")) == {}


def _planned(weather: WeatherService) -> list[Day]:
    config = get_recommender_config()
    request = make_request(endDate="2026-11-06",
                           preferences={"styles": ["nature", "sightseeing", "museums"], "pace": "moderate"})
    dates = [request.start_date + timedelta(days=i) for i in range(request.day_count)]

    async def fetch(pool: SearchPool) -> engine.WeatherByStop:
        return await weather.weather_by_stop([BARCELONA], dates, TODAY)

    async def run() -> list[Day]:
        result = await engine.generate(request, FakePlacesClient(config), config,
                                       now=datetime(2026, 10, 1, tzinfo=timezone.utc), weather=fetch)
        return [d for d in result.days if d.kind == "explore"]

    return asyncio.run(run())


def test_an_override_changes_the_planned_day(tmp_path: Path) -> None:
    """Typical days never move anything; the same date overridden with rain is planned like a rainy forecast: its
    outdoor day goes to a drier date, and its own day keeps outdoor places out of the rain."""
    config = get_recommender_config()
    outdoor = set(config.weather.daylight_categories) | set(config.weather.outdoor_categories)

    def outdoor_on(day: Day) -> list[str]:
        return [a.name for a in day.activities if a.category in outdoor and a.primary_type != "visitor_center"]

    plain = _planned(WeatherService(client=_archive_only()))
    path = _write(tmp_path / ".dev-weather.json", {
        "2026-11-03": {"precipitationChance": 90, "rainyHours": list(range(9, 18)), "sunset": "16:45"},
        **{f"2026-11-0{d}": {"precipitationChance": 5} for d in (2, 4, 5)},  # the others: a dry forecast
    })
    rainy = _planned(WeatherService(client=_archive_only(), overrides_path=path))

    assert plain[1].weather is not None and plain[1].weather.source == "typical"
    assert rainy[1].weather is not None and rainy[1].weather.source == "override"
    assert len(outdoor_on(rainy[1])) < len(outdoor_on(plain[1]))
    assert [a.place_id for a in rainy[1].activities] != [a.place_id for a in plain[1].activities]


@pytest.mark.anyio
async def test_in_production_the_file_never_reaches_a_plan(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    """The service the app builds in production has no overrides, so a day keeps its real weather."""
    path = _write(tmp_path / ".dev-weather.json", {"2026-11-03": {"precipitationChance": 90, "sunset": "16:45"}})
    monkeypatch.setenv("VERCEL_ENV", "production")
    service = get_weather_service(Settings(dev_weather_overrides=path), db=None)  # type: ignore[arg-type]
    service._client = _archive_only()
    day = Day(date=date(2026, 11, 3), day_index=0, kind="explore", stop_index=0, stop_name="Barcelona")
    await service.enrich_days([day], stops=[BARCELONA], today=TODAY)
    assert day.weather is not None and day.weather.source == "typical" and day.weather.max_precipitation_chance != 90
