#!/usr/bin/env python3
"""Seed the example trip the landing page links to ("See an example trip"): a public, read-only trip owned by the
system account, planned by the real recommender (backend/app/premade/demo.py).

    cd backend && .venv/bin/python ../scripts/seed_demo_trip.py                # write it, after confirming the project
    cd backend && .venv/bin/python ../scripts/seed_demo_trip.py --regenerate   # plan it again (spends credits)

It names the Firestore project it will write to and asks you to type that project's id first. Run it as often as you
like: a trip that already has a plan is left alone (no Geoapify credits spent), unless --regenerate. Generating it
calls the real place APIs with the keys in .env (about 60-100 Geoapify credits, once), and stores Chicago's searches
for the travelers who plan it next. For the Firestore emulator, set FIRESTORE_EMULATOR_HOST (e.g. 127.0.0.1:8080).

The page is /trip-planning?id=example-trip. Open it once while signed out afterwards: it should show the plan with no
edit controls and no assistant.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))
os.chdir(BACKEND)  # settings and the recommender's config are found from here

from app.firebase import get_db  # noqa: E402
from app.premade import demo  # noqa: E402
from recommendation_system.api.dependencies import get_places_client  # noqa: E402
from recommendation_system.places.geoapify_usage import usage as geoapify_usage  # noqa: E402


async def run(regenerate: bool) -> str:
    db = get_db()
    places = get_places_client()  # the app's own client: stored searches, and credits counted for the day
    client = await places.__anext__()
    try:
        return await demo.seed(db, client, regenerate=regenerate)
    finally:
        await places.aclose()
        await geoapify_usage.aflush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--regenerate", action="store_true", help="plan the trip again even if it has a plan")
    args = parser.parse_args()

    project = get_db().project
    emulator = os.environ.get("FIRESTORE_EMULATOR_HOST")
    target = f"the Firestore EMULATOR at {emulator} (project {project})" if emulator else f"the REAL Firestore project {project}"
    print(f"This will write the example trip '{demo.DEMO.name}' ({demo.DEMO_TRIP_ID}) and the system account "
          f"'waypoint' to {target}.")
    if input(f"Type the project id ({project}) to continue: ").strip() != project:
        print("Not confirmed. Nothing was written.")
        return 1
    try:
        print(asyncio.run(run(args.regenerate)))
    except demo.DemoSeedError as exc:
        print(f"{exc} Nothing was written.")
        return 1
    print(f"\nDone. Open /trip-planning?id={demo.DEMO_TRIP_ID} while signed out to check it.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
