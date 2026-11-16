from __future__ import annotations

import logging
from datetime import date, datetime, timezone
from typing import Any, Optional

from google.cloud.firestore import Client as FirestoreClient

from app.schemas.trip_stats import (
    ActivityStats,
    BenchmarkPercentile,
    DistanceStats,
    LocationStats,
    MemoryStats,
    MetricDistribution,
    OverallTripStatsOut,
    TripTypeStats,
    TripWrappedBenchmarkOut,
)
from app.services.browse import trip_regions

logger = logging.getLogger(__name__)

ANALYTICS_COLLECTION = "analytics"
TRIP_STATS_DOC = "tripStats"


def compute_distribution(values: list[float]) -> MetricDistribution:
    """Computes average, median, min, max, and key percentiles (p25, p75, p90)."""
    if not values:
        return MetricDistribution()
    s = sorted(values)
    n = len(s)

    def at(p: float) -> float:
        idx = int(round(p * (n - 1)))
        return float(s[min(max(idx, 0), n - 1)])

    return MetricDistribution(
        average=round(sum(s) / n, 2),
        median=round(at(0.50), 2),
        min=round(float(s[0]), 2),
        max=round(float(s[-1]), 2),
        p25=round(at(0.25), 2),
        p75=round(at(0.75), 2),
        p90=round(at(0.90), 2),
    )


def percentile_from_distribution(val: float, dist: MetricDistribution) -> float:
    """Piecewise linear interpolation estimating percentile (1 to 99) against stored distribution."""
    if dist.max <= dist.min:
        return 50.0
    if val <= dist.min:
        return 5.0
    if val >= dist.max:
        return 99.0

    points = [
        (dist.min, 0.0),
        (dist.p25, 25.0),
        (dist.median, 50.0),
        (dist.p75, 75.0),
        (dist.p90, 90.0),
        (dist.max, 99.0),
    ]

    for i in range(len(points) - 1):
        v0, p0 = points[i]
        v1, p1 = points[i + 1]
        if v0 <= val <= v1:
            if v1 == v0:
                return p0
            ratio = (val - v0) / (v1 - v0)
            return round(p0 + ratio * (p1 - p0), 1)

    return 50.0


def _parse_date(val: Any) -> Optional[date]:
    if isinstance(val, date):
        return val
    if isinstance(val, str):
        try:
            return date.fromisoformat(val[:10])
        except ValueError:
            return None
    return None


def get_overall_stats(db: FirestoreClient) -> OverallTripStatsOut:
    """Read the overall platform trip statistics from Firestore, or compute and save if missing."""
    snap = db.collection(ANALYTICS_COLLECTION).document(TRIP_STATS_DOC).get()
    if snap.exists:
        data = snap.to_dict() or {}
        try:
            return OverallTripStatsOut.model_validate(data)
        except Exception as exc:
            logger.warning("Failed parsing tripStats document: %s. Recomputing.", exc)

    return compute_and_save_overall_stats(db)


def save_overall_stats(db: FirestoreClient, stats: OverallTripStatsOut) -> None:
    """Persist overall trip stats to Firestore."""
    db.collection(ANALYTICS_COLLECTION).document(TRIP_STATS_DOC).set(
        stats.model_dump(by_alias=True)
    )


def compute_and_save_overall_stats(db: FirestoreClient) -> OverallTripStatsOut:
    """Stream all trips and aggregated subcollections, compute overall stats and percentiles, and save to Firestore."""
    trips_stream = list(db.collection("trips").stream())
    total_trips = len(trips_stream)

    road_count = 0
    dest_count = 0
    lengths: list[float] = []
    costs: list[float] = []
    activities_counts: list[float] = []
    activities_per_day_list: list[float] = []
    distances: list[float] = []
    photos_counts: list[float] = []
    journals_counts: list[float] = []
    free_stops_count = 0
    total_stops_evaluated = 0

    dest_frequencies: dict[str, int] = {}
    regions_breakdown: dict[str, int] = {}
    categories_frequencies: dict[str, int] = {}

    for snap in trips_stream:
        data = snap.to_dict() or {}
        trip_type = data.get("tripType")
        if trip_type == "road_trip":
            road_count += 1
        else:
            dest_count += 1

        # Trip length
        start_d = _parse_date(data.get("startDate"))
        end_d = _parse_date(data.get("endDate"))
        if start_d and end_d:
            days = max(1, (end_d - start_d).days + 1)
            lengths.append(float(days))
        else:
            days = 1

        # Budget & Cost
        budget_val = (data.get("preferences") or {}).get("budget")
        if isinstance(budget_val, (int, float)) and budget_val > 0:
            costs.append(float(budget_val))

        # Location data & Regions
        dest = data.get("destinationSummary") or data.get("primaryDestination") or data.get("name") or ""
        if dest:
            dest_key = dest.split("→")[0].strip()
            if dest_key:
                dest_frequencies[dest_key] = dest_frequencies.get(dest_key, 0) + 1
            for reg in trip_regions(dest):
                regions_breakdown[reg] = regions_breakdown.get(reg, 0) + 1

        # Stops / Activities
        stops = data.get("stops") or data.get("verifiedStops") or []
        num_activities = len(stops)
        if num_activities > 0:
            activities_counts.append(float(num_activities))
            activities_per_day_list.append(round(num_activities / days, 2))
            for st in stops:
                if isinstance(st, dict):
                    cat = st.get("category") or (st.get("types") or ["landmark"])[0]
                    categories_frequencies[cat] = categories_frequencies.get(cat, 0) + 1
                    cost_est = st.get("estimatedCostUsd")
                    total_stops_evaluated += 1
                    if cost_est is not None and cost_est == 0:
                        free_stops_count += 1

        # Route distance for road trips if present
        distance_meters = (data.get("route") or {}).get("distanceMeters")
        if isinstance(distance_meters, (int, float)) and distance_meters > 0:
            distances.append(round(distance_meters / 1000.0, 1))

    # Calculate percentages
    road_pct = round(road_count / total_trips * 100, 1) if total_trips > 0 else 0.0
    dest_pct = round(dest_count / total_trips * 100, 1) if total_trips > 0 else 0.0

    # Popular destinations top 10
    popular_destinations = [
        {"name": k, "count": v}
        for k, v in sorted(dest_frequencies.items(), key=lambda x: x[1], reverse=True)[:10]
    ]

    # Popular categories top 10
    popular_categories = [
        {"category": k, "count": v}
        for k, v in sorted(categories_frequencies.items(), key=lambda x: x[1], reverse=True)[:10]
    ]

    # Regions percentage
    total_region_mentions = sum(regions_breakdown.values())
    regions_percent = {
        k: round(v / total_region_mentions * 100, 1)
        for k, v in regions_breakdown.items()
    } if total_region_mentions > 0 else {}

    # Free activity ratio
    free_ratio = round(free_stops_count / total_stops_evaluated, 2) if total_stops_evaluated > 0 else 0.35

    # Distributions
    length_dist = compute_distribution(lengths if lengths else [4.0, 5.0, 7.0])
    cost_dist = compute_distribution(costs if costs else [800.0, 1200.0, 2000.0])
    act_dist = compute_distribution(activities_counts if activities_counts else [8.0, 14.0, 22.0])
    dist_dist = compute_distribution(distances if distances else [250.0, 550.0, 1100.0])

    act_stats = ActivityStats(
        average_activities=act_dist.average,
        average_activities_per_day=round(sum(activities_per_day_list) / len(activities_per_day_list), 1) if activities_per_day_list else 3.5,
        median_activities=act_dist.median,
        p25_activities=act_dist.p25,
        p75_activities=act_dist.p75,
        p90_activities=act_dist.p90,
        free_activity_ratio=free_ratio,
        popular_categories=popular_categories,
    )

    stats = OverallTripStatsOut(
        total_trips=total_trips,
        trip_types=TripTypeStats(
            road_trip_count=road_count,
            destination_count=dest_count,
            road_trip_percent=road_pct,
            destination_percent=dest_pct,
        ),
        trip_length=length_dist,
        cost=cost_dist,
        activities=act_stats,
        distance=DistanceStats(
            average_distance_km=dist_dist.average,
            median_distance_km=dist_dist.median,
            max_distance_km=dist_dist.max,
            p75_distance_km=dist_dist.p75,
            p90_distance_km=dist_dist.p90,
        ),
        memories=MemoryStats(
            average_photos=round(sum(photos_counts) / len(photos_counts), 1) if photos_counts else 18.0,
            average_journal_entries=round(sum(journals_counts) / len(journals_counts), 1) if journals_counts else 4.0,
            total_photos=int(sum(photos_counts)),
            total_journal_entries=int(sum(journals_counts)),
        ),
        location_data=LocationStats(
            popular_destinations=popular_destinations,
            regions_breakdown=regions_breakdown,
            regions_percent=regions_percent,
        ),
        updated_at=datetime.now(timezone.utc),
    )

    save_overall_stats(db, stats)
    return stats


def benchmark_trip(
    trip_id: str,
    trip_data: dict[str, Any],
    plan_data: Optional[dict[str, Any]],
    photo_count: int,
    journal_count: int,
    overall: OverallTripStatsOut,
) -> TripWrappedBenchmarkOut:
    """Benchmark an individual trip against platform-wide stats to produce Spotify Wrapped percentiles."""
    benchmarks: dict[str, BenchmarkPercentile] = {}
    superlatives: list[str] = []

    # 1. Trip Length Benchmark
    start_d = _parse_date(trip_data.get("startDate"))
    end_d = _parse_date(trip_data.get("endDate"))
    days = max(1, (end_d - start_d).days + 1) if start_d and end_d else 5
    length_pct = percentile_from_distribution(float(days), overall.trip_length)
    if length_pct >= 80:
        len_msg = f"Longer than {int(length_pct)}% of trips on Waypoint"
        superlatives.append("The Grand Expedition")
    elif length_pct <= 25:
        len_msg = f"A quick getaway: shorter than {int(100 - length_pct)}% of itineraries"
        superlatives.append("The Weekender")
    else:
        len_msg = f"A classic trip: right around the platform median of {overall.trip_length.median:.0f} days"
    benchmarks["length"] = BenchmarkPercentile(
        metric="length_days",
        value=float(days),
        platform_average=overall.trip_length.average,
        percentile=length_pct,
        rank_message=len_msg,
    )

    # 2. Cost / Budget Benchmark
    budget = (trip_data.get("preferences") or {}).get("budget") or trip_data.get("costUsd")
    if budget is not None and isinstance(budget, (int, float)) and budget > 0:
        cost_pct = percentile_from_distribution(float(budget), overall.cost)
        if cost_pct >= 85:
            cost_msg = f"Top {int(100 - cost_pct)}% luxury budget across all trips"
            superlatives.append("High Roller")
        elif cost_pct <= 30:
            cost_msg = f"Spent less than {int(100 - cost_pct)}% of travelers (High Value!)"
            superlatives.append("Budget Ninja")
        else:
            cost_msg = f"Spent right in line with the platform average (${overall.cost.average:.0f})"
        benchmarks["cost"] = BenchmarkPercentile(
            metric="budget_usd",
            value=float(budget),
            platform_average=overall.cost.average,
            percentile=cost_pct,
            rank_message=cost_msg,
        )

    # 3. Activities / Pace Benchmark
    activities_list = (plan_data or {}).get("activities") or trip_data.get("stops") or []
    act_count = len(activities_list)
    if act_count > 0:
        act_dist = MetricDistribution(
            min=overall.activities.median_activities * 0.3,
            p25=overall.activities.p25_activities,
            median=overall.activities.median_activities,
            p75=overall.activities.p75_activities,
            p90=overall.activities.p90_activities,
            max=max(overall.activities.p90_activities * 1.5, 10.0),
        )
        act_pct = percentile_from_distribution(float(act_count), act_dist)
        pace = round(act_count / days, 1)
        if act_pct >= 80:
            act_msg = f"At {pace} stops/day, more packed than {int(act_pct)}% of itineraries"
            superlatives.append("Energizer Bunny")
        elif act_pct <= 25:
            act_msg = f"At {pace} stops/day, more relaxed than {int(100 - act_pct)}% of travelers"
            superlatives.append("Slow Travel Guru")
        else:
            act_msg = f"Paced at {pace} stops per day, matching typical exploration speeds"
        benchmarks["activities"] = BenchmarkPercentile(
            metric="activities_count",
            value=float(act_count),
            platform_average=overall.activities.average_activities,
            percentile=act_pct,
            rank_message=act_msg,
        )

    # 4. Photos Benchmark
    if photo_count > 0:
        photo_dist = MetricDistribution(min=1, p25=8, median=18, p75=35, p90=60, max=150)
        photo_pct = percentile_from_distribution(float(photo_count), photo_dist)
        if photo_pct >= 75:
            photo_msg = f"Top {int(100 - photo_pct)}% of most photographed trips on Waypoint"
            superlatives.append("Shutterbug Crew")
        else:
            photo_msg = f"Captured {photo_count} memories to look back on"
        benchmarks["photos"] = BenchmarkPercentile(
            metric="photos_count",
            value=float(photo_count),
            platform_average=overall.memories.average_photos,
            percentile=photo_pct,
            rank_message=photo_msg,
        )

    # 5. Journal Benchmark
    if journal_count > 0:
        journal_dist = MetricDistribution(min=1, p25=2, median=4, p75=8, p90=15, max=30)
        j_pct = percentile_from_distribution(float(journal_count), journal_dist)
        if j_pct >= 75:
            j_msg = f"Wrote more reflections than {int(j_pct)}% of travel groups"
            superlatives.append("The Chronicler")
        else:
            j_msg = f"Penned {journal_count} journal notes on the trip"
        benchmarks["journal"] = BenchmarkPercentile(
            metric="journal_count",
            value=float(journal_count),
            platform_average=overall.memories.average_journal_entries,
            percentile=j_pct,
            rank_message=j_msg,
        )

    # 6. Road trip distance benchmark if road trip
    if trip_data.get("tripType") == "road_trip":
        distance_meters = (
            (trip_data.get("route") or {}).get("distanceMeters")
            or (trip_data.get("route") or {}).get("distance_meters")
            or ((plan_data or {}).get("route") or {}).get("distanceMeters")
            or 0
        )
        distance_km = float(distance_meters) / 1000.0
        if distance_km > 0:
            dist_dist = MetricDistribution(
                min=overall.distance.min_distance_km,
                p25=overall.distance.median_distance_km * 0.5,
                median=overall.distance.median_distance_km,
                p75=overall.distance.p75_distance_km,
                p90=overall.distance.p90_distance_km,
                max=overall.distance.max_distance_km or 2000.0,
            )
            dist_pct = percentile_from_distribution(distance_km, dist_dist)
            if dist_pct >= 75:
                superlatives.append("Road Warrior")
                dist_msg = f"Covered {distance_km:.0f} km—longer than {int(dist_pct)}% of road trips"
            else:
                dist_msg = f"Clocked {distance_km:.0f} km on the open road"
            benchmarks["distance"] = BenchmarkPercentile(
                metric="distance_km",
                value=round(distance_km, 1),
                platform_average=overall.distance.average_distance_km,
                percentile=dist_pct,
                rank_message=dist_msg,
            )

    return TripWrappedBenchmarkOut(
        trip_id=trip_id,
        benchmarks=benchmarks,
        superlatives=superlatives,
    )


def get_trip_benchmark(db: FirestoreClient, trip: Any) -> TripWrappedBenchmarkOut:
    """Get the benchmark for a trip. Returns stored benchmark if trip is finished/ended, or computes on-demand."""
    # Convert to dict if TripOut
    if hasattr(trip, "model_dump"):
        trip_data = trip.model_dump(by_alias=True, mode="json")
    elif isinstance(trip, dict):
        trip_data = trip
    else:
        trip_data = dict(trip)

    trip_id = getattr(trip, "id", None) or trip_data.get("id") or ""

    # 1. If stored benchmark exists on Firestore trip document, return it directly
    try:
        snap = db.collection("trips").document(trip_id).get()
        if snap.exists:
            stored = snap.to_dict() or {}
            wrapped_data = stored.get("wrappedBenchmark")
            if wrapped_data and isinstance(wrapped_data, dict):
                return TripWrappedBenchmarkOut.model_validate(wrapped_data)
    except Exception as exc:
        logger.debug("Failed checking stored wrappedBenchmark for trip %s: %s", trip_id, exc)

    # 2. Compute benchmark
    benchmark = compute_trip_benchmark(db, trip, trip_data=trip_data, trip_id=trip_id)

    # 3. If trip is finished or ended, persist it so it never needs recomputing
    if trip_data.get("finishedAt") or trip_data.get("endedAt"):
        save_trip_benchmark(db, trip_id, benchmark)

    return benchmark


def save_trip_benchmark(db: FirestoreClient, trip_id: str, benchmark: TripWrappedBenchmarkOut) -> None:
    """Persist the computed benchmark into the trip document."""
    try:
        db.collection("trips").document(trip_id).set(
            {"wrappedBenchmark": benchmark.model_dump(by_alias=True, mode="json")},
            merge=True,
        )
    except Exception as exc:
        logger.warning("Could not persist wrappedBenchmark for trip %s: %s", trip_id, exc)


def compute_trip_benchmark(
    db: FirestoreClient,
    trip: Any,
    trip_data: Optional[dict[str, Any]] = None,
    trip_id: Optional[str] = None,
) -> TripWrappedBenchmarkOut:
    """Perform the full benchmark computation from plan and memories."""
    from app.services import trip_album, trip_journal
    from recommendation_system.storage import repository as recommender_repo

    if trip_data is None:
        if hasattr(trip, "model_dump"):
            trip_data = trip.model_dump(by_alias=True, mode="json")
        elif isinstance(trip, dict):
            trip_data = trip
        else:
            trip_data = dict(trip)

    if trip_id is None:
        trip_id = getattr(trip, "id", None) or trip_data.get("id") or ""

    overall = get_overall_stats(db)

    # Plan data lookup
    plan_data: Optional[dict[str, Any]] = None
    try:
        plan_data = recommender_repo.load_latest(db, trip_id)
    except Exception as exc:
        logger.debug("Plan data lookup skipped or failed for trip %s: %s", trip_id, exc)

    # Album photo count lookup
    photo_count = 0
    try:
        photos = trip_album.list_photos(db, trip_id)
        photo_count = len(photos)
    except Exception as exc:
        logger.debug("Album photo count lookup skipped or failed for trip %s: %s", trip_id, exc)

    # Journal entry count lookup
    journal_count = 0
    try:
        entries = trip_journal.list_entries(db, trip_id)
        journal_count = len(entries)
    except Exception as exc:
        logger.debug("Journal entry count lookup skipped or failed for trip %s: %s", trip_id, exc)

    return benchmark_trip(
        trip_id=trip_id,
        trip_data=trip_data,
        plan_data=plan_data,
        photo_count=photo_count,
        journal_count=journal_count,
        overall=overall,
    )


def compute_and_save_trip_benchmark(db: FirestoreClient, trip: Any) -> TripWrappedBenchmarkOut:
    """Compute benchmark and immediately store on trip document (called upon finishing or ending trip)."""
    trip_id = getattr(trip, "id", None) or (trip.get("id") if isinstance(trip, dict) else "")
    benchmark = compute_trip_benchmark(db, trip, trip_id=trip_id)
    if trip_id:
        save_trip_benchmark(db, trip_id, benchmark)
    return benchmark


