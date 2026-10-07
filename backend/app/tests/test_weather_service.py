from datetime import date, datetime, timedelta, timezone
from typing import Any

import httpx
import pytest

from app.services.weather import WeatherService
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
    service = WeatherService(api_key="")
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
        "forecastDays": [
            {
                "displayDate": {"year": 2026, "month": 6, "day": 15},
                "maxTemperature": {"degrees": 82.5, "unit": "FAHRENHEIT"},
                "minTemperature": {"degrees": 64.0, "unit": "FAHRENHEIT"},
                "daytimeForecast": {
                    "precipitation": {"probability": {"percent": 20.0}},
                    "weatherCondition": {
                        "description": {"text": "Mostly Sunny"},
                        "type": "MOSTLY_SUNNY",
                    },
                },
                "sunEvents": {
                    "sunriseTime": "2026-06-15T05:15:00Z",
                    "sunsetTime": "2026-06-15T20:29:00Z",
                },
            }
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert "key=fake-weather-key" in str(request.url)
        assert "location.latitude=41.88" in str(request.url)
        assert "location.longitude=-87.62" in str(request.url)
        assert "days=10" in str(request.url)
        assert "unitsSystem=IMPERIAL" in str(request.url)
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(api_key="fake-weather-key", client=client)
        assert service.is_configured()

        res = await service.lookup_daily_forecast(41.88, -87.62, days=10)
        target_date = date(2026, 6, 15)
        assert target_date in res
        day_w = res[target_date]
        assert day_w.max_temperature == 82.5
        assert day_w.min_temperature == 64.0
        assert day_w.precipitation_likelihood == 20.0
        assert day_w.sunrise == "2026-06-15T05:15:00Z"
        assert day_w.sunset == "2026-06-15T20:29:00Z"
        assert day_w.condition == "Mostly Sunny"
        assert day_w.temperature_unit == "FAHRENHEIT"


@pytest.mark.anyio
async def test_lookup_hourly_forecast_success():
    mock_data: dict[str, Any] = {
        "forecastHours": [
            {
                "displayDateTime": "2026-06-15T09:00:00Z",
                "temperature": {"degrees": 72.0, "unit": "FAHRENHEIT"},
                "precipitation": {"probability": {"percent": 10.0}},
                "weatherCondition": {
                    "description": {"text": "Sunny"},
                    "type": "CLEAR",
                },
            },
            {
                "displayDateTime": "2026-06-15T14:00:00Z",
                "temperature": {"degrees": 81.0, "unit": "FAHRENHEIT"},
                "precipitation": {"probability": {"percent": 15.0}},
                "weatherCondition": {
                    "description": {"text": "Partly Cloudy"},
                    "type": "PARTLY_CLOUDY",
                },
            },
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        assert "key=fake-weather-key" in str(request.url)
        assert "hours=240" in str(request.url)
        return httpx.Response(200, json=mock_data)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(api_key="fake-weather-key", client=client)
        res = await service.lookup_hourly_forecast(41.88, -87.62, hours=240)

        target_date = date(2026, 6, 15)
        assert (target_date, 9) in res
        h9 = res[(target_date, 9)]
        assert h9.temperature == 72.0
        assert h9.precipitation_likelihood == 10.0
        assert h9.condition == "Sunny"

        assert (target_date, 14) in res
        h14 = res[(target_date, 14)]
        assert h14.temperature == 81.0
        assert h14.precipitation_likelihood == 15.0
        assert h14.condition == "Partly Cloudy"


@pytest.mark.anyio
async def test_enrich_days_within_10_days_and_matching():
    today = date(2026, 6, 10)
    day_in_window = today + timedelta(days=2)  # 2026-06-12 (within 10 days)
    day_past_window = today + timedelta(days=15)  # 2026-06-25 (> 10 days)
    day_historical = today - timedelta(days=2)  # 2026-06-08 (in past)

    daily_mock = {
        "forecastDays": [
            {
                "displayDate": {"year": 2026, "month": 6, "day": 12},
                "maxTemperature": {"degrees": 79.0},
                "minTemperature": {"degrees": 60.0},
                "daytimeForecast": {
                    "precipitation": {"probability": {"percent": 5.0}},
                    "weatherCondition": {"description": {"text": "Clear"}},
                },
                "sunEvents": {
                    "sunriseTime": "05:18 AM",
                    "sunsetTime": "08:30 PM",
                },
            }
        ]
    }

    hourly_mock = {
        "forecastHours": [
            {
                "displayDateTime": "2026-06-12T09:00:00Z",
                "temperature": {"degrees": 68.0},
                "precipitation": {"probability": {"percent": 0.0}},
                "weatherCondition": {"description": {"text": "Sunny"}},
            },
            {
                "displayDateTime": "2026-06-12T14:00:00Z",
                "temperature": {"degrees": 78.0},
                "precipitation": {"probability": {"percent": 5.0}},
                "weatherCondition": {"description": {"text": "Sunny"}},
            },
        ]
    }

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "days:lookup" in url_str:
            return httpx.Response(200, json=daily_mock)
        elif "hours:lookup" in url_str:
            return httpx.Response(200, json=hourly_mock)
        return httpx.Response(404)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(api_key="fake-key", client=client)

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

        # 1. Day within 10 days
        d0 = enriched[0]
        assert d0.weather is not None
        assert d0.weather.max_temperature == 79.0
        assert d0.weather.min_temperature == 60.0
        assert d0.weather.precipitation_likelihood == 5.0
        assert d0.weather.sunrise == "05:18 AM"
        assert d0.weather.sunset == "08:30 PM"
        assert d0.weather.condition == "Clear"

        # Check matched activities
        assert d0.activities[0].weather is not None
        assert d0.activities[0].weather.temperature == 68.0  # hour 9
        assert d0.activities[0].weather.condition == "Sunny"

        assert d0.activities[1].weather is not None
        assert d0.activities[1].weather.temperature == 78.0  # hour 14
        assert d0.activities[1].weather.precipitation_likelihood == 5.0

        # 2. Day past 10 days: must be None
        d1 = enriched[1]
        assert d1.weather is None
        assert d1.activities[0].weather is None

        # 3. Day in the past: must be None
        d2 = enriched[2]
        assert d2.weather is None


@pytest.mark.anyio
async def test_road_trip_transit_weather_along_paths():
    today = date(2026, 6, 10)
    transit_date = today + timedelta(days=1)

    daily_mock = {
        "forecastDays": [
            {
                "displayDate": {"year": 2026, "month": 6, "day": 11},
                "maxTemperature": {"degrees": 85.0},
                "minTemperature": {"degrees": 65.0},
                "daytimeForecast": {
                    "precipitation": {"probability": {"percent": 30.0}},
                    "weatherCondition": {"description": {"text": "Scattered Clouds"}},
                },
                "sunEvents": {"sunriseTime": "05:30:00Z", "sunsetTime": "20:45:00Z"},
            }
        ]
    }
    hourly_mock = {"forecastHours": []}

    async def mock_handler(request: httpx.Request) -> httpx.Response:
        url_str = str(request.url)
        if "days:lookup" in url_str:
            return httpx.Response(200, json=daily_mock)
        return httpx.Response(200, json=hourly_mock)

    transport = httpx.MockTransport(mock_handler)
    async with httpx.AsyncClient(transport=transport) as client:
        service = WeatherService(api_key="fake-key", client=client)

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
        assert t_day.transit_weather.condition == "Scattered Clouds"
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
