"""Story 11: the forecast through day 16, and past it what each date is typically like (Open-Meteo's archive: the
same dates, 3 days either side, in the last 5 years), refreshed to the forecast once the date comes into range."""

from __future__ import annotations

from datetime import date, datetime, timedelta, timezone
from typing import Any, Callable

import httpx
import pytest
from google.cloud import firestore

from app.services import weather as weather_module
from app.services.weather import WeatherService
from app.tests.weather_fakes import archive_response
from recommendation_system.api import service as plan_service
from recommendation_system.schemas import Activity, Day, DayWeather, HourlyForecastPoint, LatLngOut, StopOut
from recommendation_system.storage import repository as repo

TODAY = date(2026, 11, 22)
NEW_YORK = (40.71, -74.01)
STOPS = [StopOut(index=0, query="New York", name="New York", location=LatLngOut(lat=NEW_YORK[0], lng=NEW_YORK[1]),
                 radius_km=10.0)]
ARCHIVE = "archive-api.open-meteo.com"
FORECAST = "api.open-meteo.com"


def _day(d: date, i: int = 0, *, visit_at: str = "10:00") -> Day:
    return Day(date=d, day_index=i, kind="explore", stop_index=0, stop_name="New York", activities=[
        Activity(name="Central Park", category="park", start_time=visit_at, end_time="11:30",
                 location=LatLngOut(lat=40.78, lng=-73.97))])


def _forecast(request: httpx.Request, start: date, days: int) -> httpx.Response:
    """A forecast for today and the next days-1 (every place asked about), with one rainy hour at 13:00 each day."""
    dates = [start + timedelta(days=i) for i in range(days)]
    if "daily" in request.url.params:
        body: dict[str, Any] = {"daily": {
            "time": [d.isoformat() for d in dates], "temperature_2m_max": [50.0] * days,
            "temperature_2m_min": [40.0] * days, "precipitation_probability_max": [70] * days,
            "precipitation_sum": [4.2] * days, "weather_code": [61] * days,
            "sunrise": [f"{d.isoformat()}T06:50" for d in dates], "sunset": [f"{d.isoformat()}T16:30" for d in dates]}}
    else:
        hours = [(d, h) for d in dates for h in range(24)]
        body = {"hourly": {
            "time": [f"{d.isoformat()}T{h:02d}:00" for d, h in hours],
            "temperature_2m": [45.0] * len(hours),
            # 13:00 rains for sure; 14:00 is likely but barely a drizzle; 15:00 rains but isn't likely
            "precipitation_probability": [{13: 70, 14: 70, 15: 40}.get(h, 10) for _, h in hours],
            "precipitation": [{13: 1.2, 14: 0.1, 15: 3.0}.get(h, 0.0) for _, h in hours],
            "weather_code": [61] * len(hours)}}
    count = len(request.url.params["latitude"].split(","))
    return httpx.Response(200, json=[body] * count if count > 1 else body)


def _service(handler: Callable[[httpx.Request], httpx.Response], **kwargs: Any) -> tuple[WeatherService, list[httpx.Request]]:
    seen: list[httpx.Request] = []

    def record(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return handler(request)

    return WeatherService(client=httpx.AsyncClient(transport=httpx.MockTransport(record)), **kwargs), seen


def _open_meteo(**archive: Any) -> Callable[[httpx.Request], httpx.Response]:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == ARCHIVE:
            return archive_response(request, **archive)
        return _forecast(request, TODAY, int(request.url.params["forecast_days"]))
    return handler


def _hosts(requests: list[httpx.Request], host: str) -> list[httpx.Request]:
    return [r for r in requests if r.url.host == host]


@pytest.mark.anyio
async def test_the_forecast_covers_today_and_the_15_days_after_it() -> None:
    service, seen = _service(_open_meteo())
    last = _day(TODAY + timedelta(days=15))
    await service.enrich_days([last], stops=STOPS, today=TODAY)

    assert last.weather is not None and last.weather.source == "forecast"
    assert last.weather.is_historical_average is False
    assert last.weather.precipitation_mm == 4.2
    assert last.weather.max_precipitation_chance == 70.0
    assert last.weather.rainy_hours == [13]  # likely and wet; 14:00 is too light, 15:00 too unlikely
    assert last.activities[0].weather is not None and not last.activities[0].weather.is_historical_average
    assert _hosts(seen, ARCHIVE) == []


@pytest.mark.anyio
async def test_past_the_forecast_a_day_is_what_that_date_is_typically_like() -> None:
    service, seen = _service(_open_meteo(high=84.0, low=70.0, rain_mm=0.6))
    far = [_day(TODAY + timedelta(days=30), 0), _day(TODAY + timedelta(days=31), 1)]
    await service.enrich_days(far, stops=STOPS, today=TODAY)

    for day in far:
        w = day.weather
        assert w is not None and w.source == "typical" and w.is_historical_average is True
        assert (w.max_temperature, w.min_temperature) == (84.0, 70.0)
        assert w.precipitation_mm == 0.6
        assert w.precipitation_likelihood == 0 and w.max_precipitation_chance == 0  # under 1 mm isn't a rainy day
        assert w.rainy_hours == []  # an average can't say when it rains
        assert len(w.hourly_forecast) == 24  # the curve the day tile, visit tiles and album show
        visit = day.activities[0].weather
        assert visit is not None and visit.is_historical_average and visit.temperature is not None
    assert _hosts(seen, FORECAST) == []
    # One request per past year, for both dates at once (3 days either side), never one per day.
    archive = _hosts(seen, ARCHIVE)
    assert len(archive) == 5
    spans = sorted((r.url.params["start_date"], r.url.params["end_date"]) for r in archive)
    assert spans == [(f"{2026 - k}-12-19", f"{2026 - k}-12-26") for k in range(5, 0, -1)]


@pytest.mark.anyio
async def test_rain_chance_is_the_share_of_past_days_with_at_least_1_mm() -> None:
    service, _ = _service(_open_meteo(rain_mm=1.0))
    day = _day(TODAY + timedelta(days=40))
    await service.enrich_days([day], stops=STOPS, today=TODAY)
    assert day.weather is not None and day.weather.precipitation_likelihood == 100


@pytest.mark.anyio
async def test_a_trip_that_straddles_the_forecast_gets_both() -> None:
    service, seen = _service(_open_meteo())
    days = [_day(TODAY + timedelta(days=14 + i), i) for i in range(4)]
    await service.enrich_days(days, stops=STOPS, today=TODAY)

    assert [d.weather.source if d.weather else None for d in days] == ["forecast", "forecast", "typical", "typical"]
    assert [d.weather.is_historical_average if d.weather else None for d in days] == [False, False, True, True]
    assert len(_hosts(seen, ARCHIVE)) == 5


@pytest.mark.anyio
@pytest.mark.parametrize("failure", ["status", "transport"])
async def test_a_failed_archive_leaves_those_days_without_weather(failure: str) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == ARCHIVE:
            if failure == "transport":
                raise httpx.ConnectError("down")
            return httpx.Response(500, json={"error": True})
        return _forecast(request, TODAY, int(request.url.params["forecast_days"]))

    service, _ = _service(handler)
    near, far = _day(TODAY + timedelta(days=2), 0), _day(TODAY + timedelta(days=30), 1)
    await service.enrich_days([near, far], stops=STOPS, today=TODAY)  # never raises

    assert near.weather is not None and near.weather.source == "forecast"
    assert far.weather is None and far.activities[0].weather is None


@pytest.mark.anyio
async def test_sunset_is_local_time_on_that_date_with_daylight_saving() -> None:
    """Asked in November, the archive shifts July's times by EST (-5h), so its New York sunset reads 19:31. On July 1
    New York is on EDT (-4h): the sunset is 20:31."""
    service, _ = _service(_open_meteo())
    july = _day(date(2027, 7, 1))
    await service.enrich_days([july], stops=STOPS, today=TODAY)

    assert july.weather is not None
    assert july.weather.sunset == "2027-07-01T20:31"
    assert july.weather.sunrise == "2027-07-01T05:28"


@pytest.mark.anyio
async def test_a_winter_date_keeps_standard_time() -> None:
    service, _ = _service(_open_meteo(sunset_utc="21:31"))  # New York in mid December: 16:31 EST
    winter = _day(date(2026, 12, 19))
    await service.enrich_days([winter], stops=STOPS, today=TODAY)
    assert winter.weather is not None and winter.weather.sunset == "2026-12-19T16:31"


@pytest.mark.anyio
async def test_typical_days_are_remembered() -> None:
    service, seen = _service(_open_meteo())
    await service.enrich_days([_day(TODAY + timedelta(days=30))], stops=STOPS, today=TODAY)
    asked = len(_hosts(seen, ARCHIVE))
    again = _day(TODAY + timedelta(days=30))
    await service.enrich_days([again], stops=STOPS, today=TODAY)  # the trip opened again
    assert len(_hosts(seen, ARCHIVE)) == asked
    assert again.weather is not None and again.weather.source == "typical"


@pytest.mark.anyio
async def test_a_typical_day_gets_the_forecast_once_its_date_is_in_range() -> None:
    service, _ = _service(_open_meteo())
    day = _day(TODAY + timedelta(days=3))
    day.weather = DayWeather(source="typical", max_temperature=84.0,
                             hourly_forecast=[HourlyForecastPoint(time="10:00", temperature=80.0)])
    day.activities[0].weather = weather_module.ActivityWeather(temperature=80.0, is_historical_average=True)

    await service.enrich_days([day], stops=STOPS, today=TODAY)

    assert day.weather is not None and day.weather.source == "forecast" and day.weather.max_temperature == 50.0
    assert day.activities[0].weather is not None and not day.activities[0].weather.is_historical_average


def test_days_stored_before_the_source_read_as_typical_or_forecast() -> None:
    assert DayWeather.model_validate({"isHistoricalAverage": True}).source == "typical"
    assert DayWeather.model_validate({"maxTemperature": 60}).source == "forecast"
    assert DayWeather(source="typical").is_historical_average is True
    assert DayWeather(source="forecast", is_historical_average=True).is_historical_average is False


@pytest.mark.anyio
async def test_reading_a_plan_refreshes_a_typical_day_now_in_range(monkeypatch: pytest.MonkeyPatch) -> None:
    """GET /plan: a day stored as typical whose date the forecast now reaches is looked up again, and the forecast is
    stored (save_day_weather), even though every day already had weather."""
    soon = TODAY + timedelta(days=3)
    stored = _day(soon)
    stored.weather = DayWeather(source="typical", max_temperature=84.0,
                                hourly_forecast=[HourlyForecastPoint(time="10:00", temperature=80.0)])
    stored.activities[0].weather = weather_module.ActivityWeather(temperature=80.0, is_historical_average=True)
    monkeypatch.setattr(repo, "load_latest", lambda db, trip_id: {"stops": [s.model_dump(by_alias=True) for s in STOPS],
                                                                   "request": {"tripType": "destination"}})
    monkeypatch.setattr(repo, "load_days", lambda db, trip_id: [stored.model_copy(deep=True)])
    monkeypatch.setattr(repo, "read_pool", lambda db, trip_id: repo.Pool(trip_id, {n: [] for n in range(8)}))
    monkeypatch.setattr(plan_service, "datetime", _FrozenDatetime)
    saved: list[list[Day]] = []
    monkeypatch.setattr(plan_service, "_store_in_background",
                        lambda trip_id, store, db, tid, days: saved.append(days))

    service, _ = _service(_open_meteo())
    plan = await plan_service.get_plan_for_trip(None, "trip-1", weather_service=service)  # type: ignore[arg-type]

    assert plan.days[0].weather is not None and plan.days[0].weather.source == "forecast"
    assert saved and saved[0][0].weather is not None and saved[0][0].weather.source == "forecast"


class _FrozenDatetime(datetime):
    @classmethod
    def now(cls, tz: Any = None) -> "_FrozenDatetime":
        return cls(TODAY.year, TODAY.month, TODAY.day, 12, tzinfo=tz or timezone.utc)


# ---- on the emulator ------------------------------------------------------------------------------------------------

def test_storing_the_forecast_replaces_a_stored_typical_day(emulator_db: firestore.Client) -> None:
    trip_id = f"typical-refresh-{datetime.now().timestamp()}"
    soon = TODAY + timedelta(days=3)
    typical = _day(soon)
    typical.weather = DayWeather(source="typical", max_temperature=84.0,
                                 hourly_forecast=[HourlyForecastPoint(time="10:00", temperature=80.0)])
    typical.activities[0].weather = weather_module.ActivityWeather(temperature=80.0, is_historical_average=True)
    days = emulator_db.collection("trips").document(trip_id).collection("days")
    days.document(soon.isoformat()).set(typical.model_dump(by_alias=True, mode="json"))

    forecast = typical.model_copy(deep=True)
    forecast.weather = DayWeather(source="forecast", max_temperature=50.0,
                                  hourly_forecast=[HourlyForecastPoint(time="10:00", temperature=45.0)])
    forecast.activities[0].weather = weather_module.ActivityWeather(temperature=45.0)
    assert repo.save_day_weather(emulator_db, trip_id, [forecast]) == 1

    stored = Day.model_validate(days.document(soon.isoformat()).get().to_dict())
    assert stored.weather is not None and stored.weather.source == "forecast" and stored.weather.max_temperature == 50.0
    assert stored.activities[0].weather is not None and stored.activities[0].weather.temperature == 45.0
    # A forecast already stored is never replaced by a later fill (only missing or typical weather is).
    assert repo.save_day_weather(emulator_db, trip_id, [typical]) == 0


@pytest.mark.anyio
async def test_typical_days_are_cached_in_firestore(emulator_db: firestore.Client) -> None:
    # The emulator keeps documents between runs: start from no cached typical days at all.
    for cached in emulator_db.collection(weather_module.TYPICAL_CACHE).list_documents():
        cached.delete()
    point = (40.07, -74.01)
    stops = [StopOut(index=0, query="X", name="X", location=LatLngOut(lat=point[0], lng=point[1]), radius_km=10.0)]
    first, seen = _service(_open_meteo(), db=emulator_db)
    await first.enrich_days([_day(TODAY + timedelta(days=30))], stops=stops, today=TODAY)
    assert len(_hosts(seen, ARCHIVE)) == 5

    weather_module.reset_weather_state()  # another backend instance: nothing in memory
    second, seen_again = _service(_open_meteo(), db=emulator_db)
    again = _day(TODAY + timedelta(days=30))
    await second.enrich_days([again], stops=stops, today=TODAY)
    assert _hosts(seen_again, ARCHIVE) == []
    assert again.weather is not None and again.weather.source == "typical"


# ---- weather for the planner ---------------------------------------------------------------------------------------

@pytest.mark.anyio
async def test_the_planner_gets_each_stops_weather_by_date() -> None:
    service, seen = _service(_open_meteo())
    dates = [TODAY + timedelta(days=14), TODAY + timedelta(days=20)]
    found = await service.weather_by_stop(STOPS, dates, TODAY)
    assert [found[0][d].source for d in dates] == ["forecast", "typical"]
    assert found[0][dates[0]].rainy_hours == [13]


def _pool() -> Any:
    from recommendation_system.domain import LatLng as Point, ResolvedStop, SearchPool
    stop = ResolvedStop(index=0, query="New York", name="New York", place_id="ny", location=Point(*NEW_YORK),
                        radius_km=10.0)
    return SearchPool(stops=[stop], legs=[], candidates=[], bubbles=[], places_requests=0)


@pytest.mark.anyio
@pytest.mark.parametrize("trouble", ["raises", "slow"])
async def test_without_weather_in_time_the_trip_is_planned_without_it(trouble: str, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    from recommendation_system.tests.helpers import make_request

    class Trouble(WeatherService):
        async def weather_by_stop(self, stops, dates, today):  # type: ignore[no-untyped-def, override]
            if trouble == "raises":
                raise RuntimeError("down")
            await asyncio.sleep(5)
            return {0: {}}

    monkeypatch.setattr(plan_service, "WEATHER_PLAN_BUDGET_S", 0.05)
    fetch = plan_service._weather_for_planning(Trouble(), make_request(), datetime(2026, 10, 1, tzinfo=timezone.utc))
    assert fetch is not None and await fetch(_pool()) == {}
    assert plan_service._weather_for_planning(WeatherService(enabled=False), make_request(), datetime.now()) is None


def test_weather_settings_are_not_part_of_the_search() -> None:
    from recommendation_system.config import get_recommender_config
    from recommendation_system.search import search_fingerprint
    from recommendation_system.tests.helpers import make_request

    config = get_recommender_config()
    rainier = config.model_copy(update={"weather": config.weather.model_copy(update={"swap_rain_chance": 1.0})})
    assert search_fingerprint(make_request(), config) == search_fingerprint(make_request(), rainier)


@pytest.mark.anyio
async def test_a_failed_fetch_is_logged_with_its_kind(caplog: pytest.LogCaptureFixture) -> None:
    """A timeout's message is empty: the log line says what it was."""
    def handler(request: httpx.Request) -> httpx.Response:
        raise httpx.ReadTimeout("")

    service, _ = _service(handler)
    with caplog.at_level("WARNING"):
        await service.lookup_daily_forecast(*NEW_YORK)
        await service.typical_days([NEW_YORK], [TODAY + timedelta(days=30)], TODAY)
    lines = [r.getMessage() for r in caplog.records]
    assert "Error fetching Open-Meteo forecast: ReadTimeout" in lines
    assert "Error fetching the Open-Meteo archive: ReadTimeout" in lines
