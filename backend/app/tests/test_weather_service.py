from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.services.weather import WeatherService
from app.tests.weather_fakes import archive_response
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


@pytest.mark.anyio
async def test_weather_service_unconfigured():
    service = WeatherService(enabled=False)
    assert not service.is_configured()

    daily = await service.lookup_daily_forecast(41.88, -87.62)
    assert daily == {}

    hourly = await service.lookup_hourly_forecast(41.88, -87.62)
    assert hourly == {}

    day = Day(
        date=date(2026, 6, 15),
        day_index=0,
        kind="explore",
        stop_name="Chicago",
        activities=[],
    )
    enriched = await service.enrich_days([day])
    assert enriched[0].weather is None
    assert enriched[0].transit_weather is None


@pytest.mark.anyio
async def test_lookup_daily_forecast_success():
    mock_data: dict[str, Any] = {
        "daily": {
            "time": ["2026-06-15"],
            "temperature_2m_max": [82.5],
            "temperature_2m_min": [64.0],
            "precipitation_probability_max": [20],
            "weather_code": [1],
            "sunrise": ["2026-06-15T05:15"],
            "sunset": ["2026-06-15T20:29"],
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert request.url.host == "api.open-meteo.com"
        params = request.url.params
        assert (params["latitude"], params["longitude"]) == ("41.88", "-87.62")
        assert params["forecast_days"] == "10"
        assert params["temperature_unit"] == "fahrenheit" and params["timezone"] == "auto"
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(client=client)
        assert service.is_configured()

        res = await service.lookup_daily_forecast(41.88, -87.62, days=10)
        target_date = date(2026, 6, 15)
        assert target_date in res
        day_w = res[target_date]
        assert day_w.max_temperature == 82.5
        assert day_w.min_temperature == 64.0
        assert day_w.precipitation_likelihood == 20.0
        assert day_w.sunrise == "2026-06-15T05:15"
        assert day_w.sunset == "2026-06-15T20:29"
        assert day_w.condition == "Mostly Clear"
        assert day_w.temperature_unit == "FAHRENHEIT"


@pytest.mark.anyio
async def test_lookup_hourly_forecast_success():
    mock_data: dict[str, Any] = {
        "hourly": {
            "time": ["2026-06-15T09:00", "2026-06-15T14:00"],
            "temperature_2m": [72.0, 81.0],
            "precipitation_probability": [10, 15],
            "weather_code": [0, 2],
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert "temperature_2m" in request.url.params["hourly"]
        assert request.url.params["forecast_days"] == "10"  # 240 hours
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(client=client)
        res = await service.lookup_hourly_forecast(41.88, -87.62, hours=240)

        target_date = date(2026, 6, 15)
        assert (target_date, 9) in res
        h9 = res[(target_date, 9)]
        assert h9.temperature == 72.0
        assert h9.precipitation_likelihood == 10.0
        assert h9.condition == "Clear"

        assert (target_date, 14) in res
        h14 = res[(target_date, 14)]
        assert h14.temperature == 81.0
        assert h14.precipitation_likelihood == 15.0
        assert h14.condition == "Partly Cloudy"


@pytest.mark.anyio
async def test_enrich_days_real_forecast_and_historical_averages():
    today = date(2026, 6, 10)
    day_in_window = today + timedelta(days=2)  # 2026-06-12 (within 14 days -> real forecast)
    day_past_window = today + timedelta(days=20)  # 2026-06-30 (past the 16-day forecast -> typical day)
    day_historical = today - timedelta(days=2)  # 2026-06-08 (in past -> None)

    daily_mock = {
        "daily": {
            "time": ["2026-06-12"],
            "temperature_2m_max": [79.0],
            "temperature_2m_min": [60.0],
            "precipitation_probability_max": [5],
            "weather_code": [0],
            "sunrise": ["2026-06-12T05:18"],
            "sunset": ["2026-06-12T20:30"],
        }
    }

    hourly_mock = {
        "hourly": {
            "time": ["2026-06-12T09:00", "2026-06-12T10:00", "2026-06-12T14:00"],
            "temperature_2m": [68.0, 71.0, 78.0],
            "precipitation_probability": [0, 2, 5],
            "weather_code": [0, 0, 0],
        }
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "archive-api.open-meteo.com":
            return archive_response(request)
        if "daily" in request.url.params:
            return httpx.Response(200, json=daily_mock)
        elif "hourly" in request.url.params:
            return httpx.Response(200, json=hourly_mock)
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(client=client)

        act1 = Activity(
            name="Morning Museum",
            category="museums",
            start_time="09:30",
            end_time="12:00",
            location=LatLngOut(lat=41.88, lng=-87.62),
        )
        act2 = Activity(
            name="Afternoon Park",
            category="sightseeing",
            start_time="14:00",
            end_time="16:00",
            location=LatLngOut(lat=41.88, lng=-87.62),
        )

        days = [
            Day(
                date=day_in_window,
                day_index=0,
                kind="explore",
                stop_name="Chicago",
                activities=[act1, act2],
            ),
            Day(
                date=day_past_window,
                day_index=1,
                kind="explore",
                stop_name="Chicago",
                activities=[
                    Activity(
                        name="Future Activity",
                        category="sightseeing",
                        start_time="10:00",
                        end_time="12:00",
                        location=LatLngOut(lat=41.88, lng=-87.62),
                    )
                ],
            ),
            Day(
                date=day_historical,
                day_index=2,
                kind="explore",
                stop_name="Chicago",
                activities=[],
            ),
        ]

        stops = [
            StopOut(
                index=0,
                query="Chicago",
                name="Chicago",
                location=LatLngOut(lat=41.88, lng=-87.62),
                radius_km=15.0,
            )
        ]

        enriched = await service.enrich_days(
            days=days, stops=stops, is_road_trip=False, today=today
        )

        # 1. Day within 14 days: real forecast
        d0 = enriched[0]
        assert d0.weather is not None
        assert d0.weather.is_historical_average is False
        assert d0.weather.max_temperature == 79.0
        assert d0.weather.min_temperature == 60.0
        assert d0.weather.precipitation_likelihood == 5.0
        assert d0.weather.sunrise == "2026-06-12T05:18"
        assert d0.weather.sunset == "2026-06-12T20:30"
        assert d0.weather.condition == "Clear"
        assert len(d0.weather.hourly_forecast) == 3

        # Check matched activities and their hourly window forecasts
        assert d0.activities[0].weather is not None
        assert d0.activities[0].weather.temperature == 68.0  # hour 9
        assert d0.activities[0].weather.condition == "Clear"
        assert d0.activities[0].weather.is_historical_average is False
        assert len(d0.activities[0].weather.hourly_forecast) >= 2

        assert d0.activities[1].weather is not None
        assert d0.activities[1].weather.temperature == 78.0  # hour 14
        assert d0.activities[1].weather.precipitation_likelihood == 5.0

        # 2. Day past the forecast's range: what that date is typically like (the archive)
        d1 = enriched[1]
        assert d1.weather is not None
        assert d1.weather.is_historical_average is True
        assert d1.weather.max_temperature is not None
        assert d1.weather.min_temperature is not None
        assert len(d1.weather.hourly_forecast) == 24
        assert d1.activities[0].weather is not None
        assert d1.activities[0].weather.is_historical_average is True
        assert d1.activities[0].weather.temperature is not None
        assert len(d1.activities[0].weather.hourly_forecast) >= 2

        # 3. Day in the past: must be None
        d2 = enriched[2]
        assert d2.weather is None


@pytest.mark.anyio
async def test_road_trip_transit_weather_along_paths():
    today = date(2026, 6, 10)
    transit_date = today + timedelta(days=1)

    daily_mock = {
        "daily": {
            "time": ["2026-06-11"],
            "temperature_2m_max": [85.0],
            "temperature_2m_min": [65.0],
            "precipitation_probability_max": [30],
            "weather_code": [2],
            "sunrise": ["2026-06-11T05:30"],
            "sunset": ["2026-06-11T20:45"],
        }
    }
    hourly_mock: dict[str, Any] = {"hourly": {"time": []}}

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        if "daily" in request.url.params:
            return httpx.Response(200, json=daily_mock)
        return httpx.Response(200, json=hourly_mock)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(client=client)

        stops = [
            StopOut(
                index=0,
                query="Chicago",
                name="Chicago",
                location=LatLngOut(lat=41.8781, lng=-87.6298),
                radius_km=15.0,
            ),
            StopOut(
                index=1,
                query="St. Louis",
                name="St. Louis",
                location=LatLngOut(lat=38.6270, lng=-90.1994),
                radius_km=15.0,
            ),
        ]

        transit_day = Day(
            date=transit_date,
            day_index=0,
            kind="transit",
            stop_index=1,
            stop_name="Chicago → St. Louis",
            drive_minutes=280,
            route_from_km=0.0,
            route_to_km=480.0,
            activities=[
                Activity(
                    name="Springfield Lunch Stop",
                    category="food",
                    start_time="12:30",
                    end_time="13:30",
                    location=LatLngOut(lat=39.7817, lng=-89.6501),
                )
            ],
        )

        explore_day = Day(
            date=transit_date,
            day_index=1,
            kind="explore",
            stop_index=1,
            stop_name="St. Louis",
            activities=[],
        )

        days = [transit_day, explore_day]
        enriched = await service.enrich_days(
            days=days, stops=stops, is_road_trip=True, today=today
        )

        # Transit day should have transit_weather populated
        t_day = enriched[0]
        assert t_day.transit_weather is not None
        assert t_day.transit_weather.max_temperature == 85.0
        assert t_day.transit_weather.min_temperature == 65.0
        assert t_day.transit_weather.precipitation_likelihood == 30.0
        assert t_day.transit_weather.condition == "Partly Cloudy"
        assert len(t_day.transit_weather.waypoints) > 0
        assert any("Springfield" in (w.name or "") for w in t_day.transit_weather.waypoints)

        # Explore day should NOT have transit_weather
        e_day = enriched[1]
        assert e_day.transit_weather is None


def test_weather_schema_serialization_round_trip():
    day = Day(
        date=date(2026, 6, 15),
        day_index=0,
        kind="transit",
        stop_name="Transit Day",
        activities=[
            Activity(
                name="Rest Stop",
                category="rest",
                start_time="11:00",
                end_time="12:00",
                weather=ActivityWeather(
                    temperature=74.5,
                    precipitation_likelihood=12.0,
                    condition="Sunny",
                    time="11:00",
                ),
            )
        ],
        weather=DayWeather(
            max_temperature=80.0,
            min_temperature=62.0,
            precipitation_likelihood=10.0,
            sunrise="05:30 AM",
            sunset="08:45 PM",
            condition="Clear",
        ),
        transit_weather=TransitWeather(
            summary="Clear drive corridor",
            condition="Clear",
            max_temperature=82.0,
            min_temperature=60.0,
            precipitation_likelihood=15.0,
            waypoints=[
                WaypointWeather(
                    name="Midpoint",
                    location=LatLngOut(lat=40.0, lng=-88.5),
                    temperature=80.0,
                    condition="Sunny",
                )
            ],
        ),
    )

    doc = day.model_dump(by_alias=True, mode="json")

    # Check camelCase fields as stored in Firestore
    assert "weather" in doc
    assert doc["weather"]["maxTemperature"] == 80.0
    assert doc["weather"]["precipitationLikelihood"] == 10.0
    assert doc["weather"]["sunrise"] == "05:30 AM"

    assert "transitWeather" in doc
    assert doc["transitWeather"]["maxTemperature"] == 82.0
    assert doc["transitWeather"]["waypoints"][0]["name"] == "Midpoint"

    assert doc["activities"][0]["weather"]["temperature"] == 74.5
    assert doc["activities"][0]["weather"]["time"] == "11:00"

    # Deserialize back
    restored = Day.model_validate(doc)
    assert restored.weather is not None
    assert restored.weather.max_temperature == 80.0
    assert restored.weather.condition == "Clear"
    assert restored.transit_weather is not None
    assert restored.transit_weather.waypoints[0].name == "Midpoint"
    assert restored.activities[0].weather is not None
    assert restored.activities[0].weather.temperature == 74.5


@pytest.mark.anyio
async def test_enrich_days_asks_for_every_spot_in_one_request_per_kind():
    """A plan's visits are at dozens of spots: their forecasts come back from one batched request each for daily
    and hourly weather (Open-Meteo answers a comma-separated list of places with a list of forecasts)."""
    today = date(2026, 6, 12)
    spots = [(41.88 + 0.03 * i, -87.62 - 0.03 * i) for i in range(6)]
    requests: list[httpx.Request] = []

    def forecast(kind: str, n: int) -> dict[str, Any]:
        if kind == "daily":
            return {"daily": {"time": ["2026-06-12"], "temperature_2m_max": [80.0 + n], "temperature_2m_min": [60.0],
                              "precipitation_probability_max": [5], "weather_code": [0],
                              "sunrise": ["2026-06-12T05:18"], "sunset": ["2026-06-12T20:30"]}}
        return {"hourly": {"time": ["2026-06-12T10:00"], "temperature_2m": [70.0 + n],
                           "precipitation_probability": [0], "weather_code": [0]}}

    async def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        n = len(request.url.params["latitude"].split(","))
        kind = "daily" if "daily" in request.url.params else "hourly"
        body = [forecast(kind, i) for i in range(n)]
        return httpx.Response(200, json=body if n > 1 else body[0])

    async with httpx.AsyncClient(transport=httpx.MockTransport(handler)) as client:
        acts = [Activity(name=f"Spot {i}", category="museum", start_time="10:00", end_time="11:00",
                         location=LatLngOut(lat=lat, lng=lng)) for i, (lat, lng) in enumerate(spots)]
        day = Day(date=today, day_index=0, kind="explore", stop_index=0, stop_name="Chicago", activities=acts)
        stops = [StopOut(index=0, query="Chicago", name="Chicago", location=LatLngOut(lat=41.88, lng=-87.62),
                         radius_km=15.0)]
        await WeatherService(client=client).enrich_days(days=[day], stops=stops, today=today)

    assert len(requests) == 2  # one daily, one hourly, for all six spots
    assert day.weather is not None and day.weather.max_temperature == 80.0
    # Each spot gets its own place's forecast, in the order asked for.
    assert [a.weather.temperature for a in acts if a.weather] == [70.0 + i for i in range(6)]


def _trip_days(today: date) -> list[Day]:
    return [Day(date=today + timedelta(days=1), day_index=0, kind="explore", stop_index=0, stop_name="Chicago",
                activities=[Activity(place_id=f"p{i}", name=f"Stop {i}", category="sightseeing", start_time="10:00",
                                     end_time="11:00", location=LatLngOut(lat=41.88 + i * 0.05, lng=-87.62))
                            for i in range(5)])]


@pytest.mark.anyio
async def test_an_overloaded_open_meteo_is_asked_once_then_left_alone():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        return httpx.Response(503, json={"error": True, "reason": "The service is overloaded"})

    service = WeatherService(enabled=True, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    today = datetime.now(timezone.utc).date()
    stops = [StopOut(index=0, query="Chicago", name="Chicago", location=LatLngOut(lat=41.88, lng=-87.62),
                     radius_km=10, days=1)]
    await service.enrich_days(days=_trip_days(today), stops=stops, today=today)
    first = len(calls)
    assert first <= 2  # the batched daily and hourly requests: no one-per-place retries
    await service.enrich_days(days=_trip_days(today), stops=stops, today=today)
    assert len(calls) == first  # backing off: not asked again right away


@pytest.mark.anyio
async def test_forecasts_are_remembered_across_reads():
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request.url.params["latitude"])
        count = len(request.url.params["latitude"].split(","))
        return httpx.Response(200, json=[{"daily": {}, "hourly": {}}] * count if count > 1 else {"daily": {}, "hourly": {}})

    service = WeatherService(enabled=True, client=httpx.AsyncClient(transport=httpx.MockTransport(handler)))
    today = datetime.now(timezone.utc).date()
    await service.enrich_days(days=_trip_days(today), today=today)
    first = len(calls)
    assert first > 0
    await service.enrich_days(days=_trip_days(today), today=today)  # the trip opened again
    assert len(calls) == first
