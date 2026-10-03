# Recommendation System Output Samples

This folder contains scripts and sample output JSON files from the Waypoint recommendation engine and two-tier scheduler.

## Files

1. **`raw_generate_response.json`**:
   The native Pydantic dump of `GenerateResponse` directly from `recommendation_system.engine.generate()`.
   Contains:
   - `stops`: Searched regions/cities.
   - `days`: Day-by-day scheduled activities with time windows and scores.
   - `legs`: Transit leg distances and estimated transit times.
   - `suggestions`: Candidate places evaluated along the route.

2. **`tiered_plan_response.json`**:
   The Two-Tiered Plan produced by `scheduling.builder.build_two_tier_plan(generate_response)`.
   Separates:
   - **Tier 1 (`tier1MainStops`, `tier1RouteWaypoints`)**: Highway corridor stops, single-attraction promotions, pass-through stops, and roadside detours.
   - **Tier 2 (`activities`, `daysSchedule`)**: Micro places and intra-city schedules.

3. **`frontend_macro_locations.json`**:
   The Tier 1 stops formatted as `TripLocation[]` matching the exact schema expected by `frontend/src/app/trip-planning/page.tsx` and `frontend/src/components/TripMap.tsx`.

4. **`frontend_micro_locations.json`**:
   The Tier 2 local activities grouped by city, ready to be rendered when a user clicks into a specific city stop.

## How to Re-generate

Run from the `backend/` directory:

```bash
PYTHONPATH=app:. .venv/bin/python -m tests.recommender_output.export_recommender_json
```

Or run the test suite:

```bash
PYTHONPATH=app:. .venv/bin/python -m pytest tests/recommender_output/test_recommender_output.py
```
