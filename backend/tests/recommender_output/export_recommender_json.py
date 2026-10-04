"""Exporter script to run the recommendation engine and generate sample output JSONs.

Produces:
1. raw_generate_response.json: The direct Pydantic model dump from recommendation engine.
2. tiered_plan_response.json: The Two-Tiered plan with promoted highway waypoints & city schedules.
3. frontend_macro_locations.json: Tier 1 TripLocation[] ready for Next.js and TripMap.
4. frontend_micro_locations.json: Tier 2 local activities grouped by city.

Usage from backend/:
    PYTHONPATH=app:. .venv/bin/python -m tests.recommender_output.export_recommender_json
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
from typing import Any

from recommendation_system import engine
from recommendation_system.config import load_config
from recommendation_system.schemas import GenerateRequest, GenerateResponse
from recommendation_system.tests.fakes.places import FakePlacesClient
from recommendation_system.tests.helpers import stop
from scheduling.adapters import to_frontend_macro_trip_locations, to_frontend_micro_trip_locations
from scheduling.builder import build_two_tier_plan


def make_sample_road_trip_request() -> GenerateRequest:
    """Creates a sample multi-stop Midwest road trip request for testing."""
    return GenerateRequest.model_validate({
        "tripType": "road_trip",
        "startDate": "2026-11-02",
        "endDate": "2026-11-06",
        "stops": [
            stop("Chicago"),
            stop("West Lafayette"),
            stop("Dallas"),
        ],
        "preferences": {
            "styles": ["sightseeing", "landmarks", "museums", "nature", "food"],
            "pace": "moderate",
            "stopFrequency": "some",
        },
    })


async def run_and_export(output_dir: Path | None = None) -> dict[str, Any]:
    target_dir = output_dir or Path(__file__).parent
    target_dir.mkdir(parents=True, exist_ok=True)

    config = load_config()
    request = make_sample_road_trip_request()
    now = datetime(2026, 11, 2, 8, 0, tzinfo=timezone.utc)

    # 1. Run the recommendation engine with FakePlacesClient (deterministic, offline, zero API quota)
    client = FakePlacesClient(config)
    generation_result = await engine.generate(request, client, config, now=now)

    # 2. Build the native GenerateResponse
    generate_response = GenerateResponse(
        trip_id="test-trip-midwest-101",
        generated_at=now,
        config_version=config.version,
        reused_search_pool=False,
        places_requests=generation_result.places_requests,
        stops=generation_result.stops,
        legs=generation_result.legs,
        days=generation_result.days,
        counts=generation_result.counts,
        suggestions=generation_result.suggestions(config.selection.suggestions_in_response),
        warnings=generation_result.warnings,
    )
    raw_response_dict = generate_response.model_dump(by_alias=True, mode="json")

    # 3. Build the 2-Tiered Plan (Macro stops + promoted waypoints + micro city activities)
    tiered_plan = build_two_tier_plan(generate_response, trip_title="Chicago to Dallas Road Trip")
    tiered_plan_dict = tiered_plan.model_dump(by_alias=True, mode="json")

    # 4. Convert to exact Frontend TripLocation[] shapes
    macro_locations = to_frontend_macro_trip_locations(tiered_plan)

    micro_by_stop: dict[str, list[dict[str, Any]]] = {}
    for stop_item in tiered_plan.tier1_main_stops:
        micro_by_stop[stop_item.name] = to_frontend_micro_trip_locations(stop_item)

    # 5. Write the output JSON files
    raw_file = target_dir / "raw_generate_response.json"
    tiered_file = target_dir / "tiered_plan_response.json"
    macro_file = target_dir / "frontend_macro_locations.json"
    micro_file = target_dir / "frontend_micro_locations.json"

    raw_file.write_text(json.dumps(raw_response_dict, indent=2), encoding="utf-8")
    tiered_file.write_text(json.dumps(tiered_plan_dict, indent=2), encoding="utf-8")
    macro_file.write_text(json.dumps(macro_locations, indent=2), encoding="utf-8")
    micro_file.write_text(json.dumps(micro_by_stop, indent=2), encoding="utf-8")

    return {
        "raw_response": raw_response_dict,
        "tiered_plan": tiered_plan_dict,
        "macro_locations": macro_locations,
        "micro_by_stop": micro_by_stop,
    }


def main() -> None:
    print("Running recommendation engine and exporting output JSONs...")
    results = asyncio.run(run_and_export())
    print(f"Exported raw_generate_response.json ({len(results['raw_response'].get('days', []))} days)")
    main_stops = results["tiered_plan"].get("tier1MainStops", results["tiered_plan"].get("tier1_main_stops", []))
    print(f"Exported tiered_plan_response.json ({len(main_stops)} macro stops)")
    print(f"Exported frontend_macro_locations.json ({len(results['macro_locations'])} locations)")
    print(f"Exported frontend_micro_locations.json ({len(results['micro_by_stop'])} cities)")
    print("All output JSON files successfully written!")


if __name__ == "__main__":
    main()
