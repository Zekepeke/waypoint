"""Tests for generating recommendation system JSON outputs."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from tests.recommender_output.export_recommender_json import run_and_export


@pytest.mark.anyio
async def test_recommender_output_json_generation(tmp_path: Path):
    """Verifies that the recommendation engine runs and exports all expected JSON outputs."""
    results = await run_and_export(output_dir=tmp_path)

    # 1. Raw response assertions
    assert "stops" in results["raw_response"]
    assert "days" in results["raw_response"]
    assert len(results["raw_response"]["stops"]) == 3
    assert (tmp_path / "raw_generate_response.json").exists()

    # 2. Tiered plan assertions
    assert "tier1MainStops" in results["tiered_plan"] or "tier1_main_stops" in results["tiered_plan"]
    assert "tier1RouteWaypoints" in results["tiered_plan"] or "tier1_route_waypoints" in results["tiered_plan"]
    assert (tmp_path / "tiered_plan_response.json").exists()

    # 3. Frontend macro locations assertions
    macro_locs = results["macro_locations"]
    assert len(macro_locs) >= 3
    for loc in macro_locs:
        assert "id" in loc
        assert "name" in loc
        assert "latitude" in loc
        assert "longitude" in loc
        assert "geometry" in loc
        assert "location" in loc["geometry"]
        assert "lat" in loc["geometry"]["location"]
        assert "lng" in loc["geometry"]["location"]
        assert "suggestions" in loc
    assert (tmp_path / "frontend_macro_locations.json").exists()

    # 4. Frontend micro locations assertions
    micro_stops = results["micro_by_stop"]
    assert "Chicago" in micro_stops or any("Chicago" in k for k in micro_stops)
    assert (tmp_path / "frontend_micro_locations.json").exists()

    # Confirm raw files can be loaded back as valid JSON
    with open(tmp_path / "raw_generate_response.json") as f:
        loaded_raw = json.load(f)
        assert loaded_raw["tripId"] == "test-trip-midwest-101"
