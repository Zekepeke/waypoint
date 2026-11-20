from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional
from pydantic import BaseModel, ConfigDict, Field
from pydantic.alias_generators import to_camel


class _CamelModel(BaseModel):
    model_config = ConfigDict(alias_generator=to_camel, populate_by_name=True)


class TripTypeStats(_CamelModel):
    road_trip_count: int = 0
    destination_count: int = 0
    road_trip_percent: float = 0.0
    destination_percent: float = 0.0


class MetricDistribution(_CamelModel):
    average: float = 0.0
    median: float = 0.0
    min: float = 0.0
    max: float = 0.0
    p25: float = 0.0
    p75: float = 0.0
    p90: float = 0.0


class ActivityStats(_CamelModel):
    average_activities: float = 0.0
    average_activities_per_day: float = 0.0
    median_activities: float = 0.0
    p25_activities: float = 0.0
    p75_activities: float = 0.0
    p90_activities: float = 0.0
    free_activity_ratio: float = 0.0
    popular_categories: list[dict[str, Any]] = Field(default_factory=list)


class LocationStats(_CamelModel):
    popular_destinations: list[dict[str, Any]] = Field(default_factory=list)
    regions_breakdown: dict[str, int] = Field(default_factory=dict)
    regions_percent: dict[str, float] = Field(default_factory=dict)


class DistanceStats(_CamelModel):
    average_distance_km: float = 0.0
    median_distance_km: float = 0.0
    min_distance_km: float = 0.0
    max_distance_km: float = 0.0
    p75_distance_km: float = 0.0
    p90_distance_km: float = 0.0


class MemoryStats(_CamelModel):
    average_photos: float = 0.0
    average_journal_entries: float = 0.0
    total_photos: int = 0
    total_journal_entries: int = 0


class OverallTripStatsOut(_CamelModel):
    total_trips: int = 0
    trip_types: TripTypeStats = Field(default_factory=TripTypeStats)
    trip_length: MetricDistribution = Field(default_factory=MetricDistribution)
    cost: MetricDistribution = Field(default_factory=MetricDistribution)
    activities: ActivityStats = Field(default_factory=ActivityStats)
    distance: DistanceStats = Field(default_factory=DistanceStats)
    memories: MemoryStats = Field(default_factory=MemoryStats)
    location_data: LocationStats = Field(default_factory=LocationStats)
    updated_at: datetime = Field(default_factory=lambda: datetime.now(timezone.utc))


class BenchmarkPercentile(_CamelModel):
    metric: str
    value: float
    platform_average: float
    percentile: float
    rank_message: str


class TripWrappedBenchmarkOut(_CamelModel):
    trip_id: str
    benchmarks: dict[str, BenchmarkPercentile] = Field(default_factory=dict)
    superlatives: list[str] = Field(default_factory=list)
