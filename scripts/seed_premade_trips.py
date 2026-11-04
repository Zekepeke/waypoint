#!/usr/bin/env python3
"""Seed the landing page's premade trips into Firestore (ten public, unlisted, read-only trips owned by a system
account, plus the summary the landing page's cards read).

    cd backend && .venv/bin/python ../scripts/seed_premade_trips.py --dry-run   # check the data, write nothing
    cd backend && .venv/bin/python ../scripts/seed_premade_trips.py             # write, after confirming the project

It names the Firestore project it will write to and asks you to type that project's id first. Run it as often as you
like: it replaces its own documents and leaves everything else alone. Needs the Firestore composite index from
firestore.indexes.json to be deployed (for Browse Trips; the premade trips themselves don't use it).

Road trips (Pacific Coast Highway, Route 66, Italy) have their driving route computed once here, with Mapbox
(MAPBOX_API_KEY from .env), and stored, so that no visitor's first view has to. `--skip-routes` leaves that out.
For the Firestore emulator, set FIRESTORE_EMULATOR_HOST (e.g. 127.0.0.1:8080) and add --skip-routes.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path
from typing import Optional

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)  # settings and the recommender's config are found from here

from app.config import get_settings  # noqa: E402
from app.firebase import get_db  # noqa: E402
from app.premade import seed  # noqa: E402
from app.premade.data import TRIPS  # noqa: E402


def print_report(report: seed.SeedReport) -> None:
    width = max(len(t.trip_id) for t in report.trips)
    print(f"{'trip':<{width}}  days  visits  route")
    for t in report.trips:
        removed = f"  (removed {t.stale_days_removed} old days)" if t.stale_days_removed else ""
        print(f"{t.trip_id:<{width}}  {t.days:>4}  {t.visits:>6}  {t.route}{removed}")


def mapbox_route_fn() -> Optional[seed.RouteFn]:
    from app.services.places import PlacesService

    settings = get_settings()
    service = PlacesService(geoapify_key=settings.geoapify_api_key, mapbox_token=settings.mapbox_api_key)
    if not service.is_configured():
        return None

    async def route(coords: list[tuple[float, float]]) -> Optional[dict]:
        result = await service.calculate_multi_stop_route(coords, raise_on_unroutable=True)
        if result is None:
            return None
        return {
            "distanceMeters": result.distance_meters,
            "durationSeconds": result.duration_seconds,
            "distanceText": result.distance_text,
            "durationText": result.duration_text,
            "overviewPolyline": result.overview_polyline,
            "points": result.points,
        }

    return route


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="validate the data and print what would be written; no database")
    parser.add_argument("--skip-routes", action="store_true", help="don't compute the road trips' driving routes")
    args = parser.parse_args()

    if args.dry_run:
        report = seed.plan(TRIPS)
        print_report(report)
        print("\nDry run: every trip's documents validate. Nothing was written, and no database was contacted.")
        return 0

    project = get_settings().firebase_project_id
    if not project:
        print("FIREBASE_PROJECT_ID isn't set in .env, so there is no project to name. Nothing was written.")
        return 1
    emulator = os.environ.get("FIRESTORE_EMULATOR_HOST")
    target = f"the Firestore EMULATOR at {emulator} (project {project})" if emulator else f"the REAL Firestore project {project}"
    print(f"This will write {len(TRIPS)} premade trips, the system account 'waypoint' and the landing summary to {target}.")
    if input(f"Type the project id ({project}) to continue: ").strip() != project:
        print("Not confirmed. Nothing was written.")
        return 1

    route_fn = None if args.skip_routes else mapbox_route_fn()
    if route_fn is None and not args.skip_routes:
        print("MAPBOX_API_KEY isn't set: road trips are written without their route (their first view will compute it).")
    report = asyncio.run(seed.seed(get_db(), TRIPS, route_fn=route_fn))
    print_report(report)
    missing = [t.trip_id for t in report.trips if t.route == "missing"]
    if missing:
        print(f"\nNo stored route for: {', '.join(missing)}. Open each once, or fix the Mapbox key and run again.")
    print("\nDone. Open each trip once while signed out, so no visitor triggers the one-time weather fill.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
