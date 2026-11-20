"""Tests for platform trip stats and Trip Wrapped benchmarks (app/services/trip_stats.py, /trips/stats/*, /trips/{tripId}/benchmark)."""

from __future__ import annotations

from datetime import date, datetime, timezone
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.dependencies import get_db, optional_profile, require_profile
from app.main import app
from app.schemas.trip_stats import MetricDistribution, OverallTripStatsOut
from app.schemas.trips import TripOut
from app.schemas.users import UserOut
from app.services import trip_stats
from app.tests.test_trip_album import FakeDb, _trip, _user


@pytest.fixture(autouse=True)
def _clear_overrides():
    yield
    for dep in (get_db, optional_profile, require_profile):
        app.dependency_overrides.pop(dep, None)


def _client(db: FakeDb, uid: str = "u1") -> TestClient:
    caller = _user(uid)
    app.dependency_overrides[get_db] = lambda: db
    app.dependency_overrides[require_profile] = lambda: caller
    app.dependency_overrides[optional_profile] = lambda: caller
    return TestClient(app)


def test_compute_distribution_empty():
    dist = trip_stats.compute_distribution([])
    assert dist.average == 0.0
    assert dist.median == 0.0


def test_compute_distribution_values():
    vals = [10.0, 20.0, 30.0, 40.0, 50.0]
    dist = trip_stats.compute_distribution(vals)
    assert dist.average == 30.0
    assert dist.median == 30.0
    assert dist.min == 10.0
    assert dist.max == 50.0
    assert dist.p25 == 20.0
    assert dist.p75 == 40.0
    assert dist.p90 == 50.0


def test_percentile_from_distribution():
    dist = MetricDistribution(
        average=30.0,
        median=30.0,
        min=10.0,
        max=50.0,
        p25=20.0,
        p75=40.0,
        p90=45.0,
    )
    # Below min
    assert trip_stats.percentile_from_distribution(5.0, dist) == 5.0
    # Above max
    assert trip_stats.percentile_from_distribution(60.0, dist) == 99.0
    # At median
    assert trip_stats.percentile_from_distribution(30.0, dist) == 50.0
    # Between min and p25
    p = trip_stats.percentile_from_distribution(15.0, dist)
    assert 5.0 < p < 25.0


def test_compute_and_save_overall_stats():
    db = FakeDb()
    db.store["trips/t1"] = {
        "id": "t1",
        "name": "Japan Adventure",
        "tripType": "destination",
        "startDate": "2026-05-01",
        "endDate": "2026-05-10",
        "destinationSummary": "Tokyo, Japan",
        "preferences": {"budget": 3500.0},
        "stops": [{"name": "Shibuya"}, {"name": "Shinjuku"}],
    }
    db.store["trips/t2"] = {
        "id": "t2",
        "name": "Pacific Coast Highway",
        "tripType": "road_trip",
        "startDate": "2026-06-01",
        "endDate": "2026-06-04",
        "destinationSummary": "San Francisco, CA → Los Angeles, CA",
        "preferences": {"budget": 1200.0},
        "stops": [{"name": "Monterey"}, {"name": "Big Sur"}, {"name": "Santa Barbara"}],
        "route": {"distanceMeters": 800000},
    }

    stats = trip_stats.compute_and_save_overall_stats(db)
    assert stats.total_trips == 2
    assert stats.trip_types.road_trip_count == 1
    assert stats.trip_types.destination_count == 1
    assert stats.trip_types.road_trip_percent == 50.0
    assert stats.trip_types.destination_percent == 50.0
    assert stats.trip_length.min == 4.0
    assert stats.trip_length.max == 10.0
    assert stats.cost.min == 1200.0
    assert stats.cost.max == 3500.0

    # Test reading back from Firestore
    saved = trip_stats.get_overall_stats(db)
    assert saved.total_trips == 2
    assert saved.trip_types.road_trip_count == 1


def test_benchmark_trip_superlatives():
    overall = OverallTripStatsOut(
        total_trips=100,
        trip_length=MetricDistribution(average=5.0, median=5.0, min=2.0, max=14.0, p25=3.0, p75=7.0, p90=10.0),
        cost=MetricDistribution(average=1500.0, median=1400.0, min=400.0, max=5000.0, p25=900.0, p75=2200.0, p90=3800.0),
        activities=trip_stats.ActivityStats(
            average_activities=12.0,
            median_activities=10.0,
            p25_activities=6.0,
            p75_activities=16.0,
            p90_activities=22.0,
        ),
        distance=trip_stats.DistanceStats(
            average_distance_km=450.0,
            median_distance_km=400.0,
            p75_distance_km=800.0,
            p90_distance_km=1200.0,
            min_distance_km=50.0,
            max_distance_km=2000.0,
        ),
    )

    # 1. Luxury long road trip
    trip_data = {
        "id": "t_lux",
        "tripType": "road_trip",
        "startDate": "2026-07-01",
        "endDate": "2026-07-14",  # 14 days (at max)
        "preferences": {"budget": 4500.0},  # high budget
        "route": {"distanceMeters": 1500000},  # 1500 km
    }
    plan_data = {
        "activities": [{"name": f"Stop {i}"} for i in range(25)],
    }
    benchmark = trip_stats.benchmark_trip(
        trip_id="t_lux",
        trip_data=trip_data,
        plan_data=plan_data,
        photo_count=20,
        journal_count=5,
        overall=overall,
    )
    assert "The Grand Expedition" in benchmark.superlatives
    assert "High Roller" in benchmark.superlatives
    assert "Road Warrior" in benchmark.superlatives
    assert "Energizer Bunny" in benchmark.superlatives
    assert "length" in benchmark.benchmarks
    assert "cost" in benchmark.benchmarks
    assert "activities" in benchmark.benchmarks
    assert "photos" in benchmark.benchmarks
    assert "journal" in benchmark.benchmarks
    assert "distance" in benchmark.benchmarks

    # 2. Budget weekender
    trip_data_quick = {
        "id": "t_quick",
        "tripType": "destination",
        "startDate": "2026-08-01",
        "endDate": "2026-08-02",  # 2 days
        "preferences": {"budget": 300.0},
    }
    benchmark_quick = trip_stats.benchmark_trip(
        trip_id="t_quick",
        trip_data=trip_data_quick,
        plan_data=None,
        photo_count=0,
        journal_count=0,
        overall=overall,
    )
    assert "The Weekender" in benchmark_quick.superlatives
    assert "Budget Ninja" in benchmark_quick.superlatives


def test_api_overall_stats_and_recompute():
    db = FakeDb()
    db.store["trips/t1"] = {
        "id": "t1",
        "name": "Paris Highlights",
        "tripType": "destination",
        "startDate": "2026-05-01",
        "endDate": "2026-05-06",
        "destinationSummary": "Paris, France",
        "preferences": {"budget": 1800.0},
        "stops": [{"name": "Eiffel Tower"}, {"name": "Louvre"}],
    }
    client = _client(db)

    # Recompute via API
    resp_recompute = client.post("/trips/stats/recompute")
    assert resp_recompute.status_code == 200
    data = resp_recompute.json()
    assert data["totalTrips"] == 1
    assert data["tripTypes"]["destinationCount"] == 1

    # Read overall stats via API
    resp_get = client.get("/trips/stats/overall")
    assert resp_get.status_code == 200
    assert resp_get.json()["totalTrips"] == 1


def test_api_trip_benchmark():
    db = FakeDb()
    trip = _trip(db)  # trip id t1, owner u1
    client = _client(db, uid="owner")

    # Call benchmark endpoint
    resp = client.get(f"/trips/{trip.id}/benchmark")
    assert resp.status_code == 200
    data = resp.json()
    assert data["tripId"] == trip.id
    assert "benchmarks" in data
    assert "superlatives" in data


def test_stored_benchmark_returned_without_recomputing():
    db = FakeDb()
    db.store["trips/t1"] = {
        "id": "t1",
        "finishedAt": "2026-05-10T12:00:00Z",
        "wrappedBenchmark": {
            "tripId": "t1",
            "benchmarks": {
                "length": {
                    "metric": "length_days",
                    "value": 7.0,
                    "platformAverage": 5.0,
                    "percentile": 85.0,
                    "rankMessage": "Frozen comparison",
                }
            },
            "superlatives": ["The Grand Expedition"],
        },
    }

    # Calling get_trip_benchmark should return the frozen stored benchmark
    bench = trip_stats.get_trip_benchmark(db, {"id": "t1", "finishedAt": "2026-05-10T12:00:00Z"})
    assert bench.trip_id == "t1"
    assert bench.superlatives == ["The Grand Expedition"]
    assert bench.benchmarks["length"].rank_message == "Frozen comparison"

