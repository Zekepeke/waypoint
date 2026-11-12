"""Give every existing trip its derivedStyles (the styles its plan shows, recommendation_system/trip_styles.py),
mapPoints (where it goes, for Browse Trips' map preview, app/services/trip_preview.py) and dailyCostUsd (what its plan
spends a day, recommendation_system/budget/summary.py, for matching Suggested for You to what a traveler spends; only
for plans with costs).

Browse Trips files a trip made without choosing styles under these. New and regenerated plans store them, and a
legacy trip gets them the next time its plan is read; this converts the rest at once. Only those fields are
written: no version bump, no updatedAt, nothing else on the trip changes.

Safe to run again: a trip that already has all three (even empty lists) is left alone, unless --all. A trip
with no plan yet is skipped (it gets them when its plan is generated).
Uses the Firebase credentials in the repo's .env, so this talks to the project that file points at.

    cd backend && .venv/bin/python ../scripts/backfill_trip_styles.py --dry-run   # print what would change
    cd backend && .venv/bin/python ../scripts/backfill_trip_styles.py             # write it
    cd backend && .venv/bin/python ../scripts/backfill_trip_styles.py --all       # work every trip's out again
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

BACKEND = Path(__file__).resolve().parent.parent / "backend"
sys.path.insert(0, str(BACKEND))

from google.cloud.firestore import Client as FirestoreClient  # noqa: E402

from app.config import get_settings  # noqa: E402
from app.firebase import get_db  # noqa: E402
from app.repositories.trips import TRIPS  # noqa: E402
from app.services.trip_preview import map_points  # noqa: E402
from recommendation_system.budget.summary import daily_cost_usd  # noqa: E402
from recommendation_system.config import RecommenderConfig, get_recommender_config  # noqa: E402
from recommendation_system.storage import repository as plans  # noqa: E402
from recommendation_system.trip_styles import derive_styles  # noqa: E402


def run(db: FirestoreClient, config: RecommenderConfig, *, dry_run: bool, every_trip: bool) -> dict[str, int]:
    counts = {"converted": 0, "already": 0, "no_plan": 0, "failed": 0}
    for snap in db.collection(TRIPS).stream():
        data = snap.to_dict() or {}
        if "derivedStyles" in data and "mapPoints" in data and "dailyCostUsd" in data and not every_trip:
            counts["already"] += 1
            continue
        try:
            latest = plans.load_latest(db, snap.id)
            days = plans.load_days(db, snap.id) if latest else []
        except Exception as exc:  # one unreadable plan doesn't stop the rest
            print(f"{snap.id}: FAILED reading its plan: {exc!r}")
            counts["failed"] += 1
            continue
        if not days:
            counts["no_plan"] += 1
            continue
        styles = derive_styles(days, config)
        daily = daily_cost_usd(days, float((latest or {}).get("transitPerDayUsd") or 0.0))
        points = map_points(latest or {}, bool(data.get("roundTrip") or data.get("isRoundTrip")))
        chosen = (data.get("preferences") or {}).get("tripStyles") or (data.get("preferences") or {}).get("styles")
        note = "  (owner chose styles: these only fill in if they're removed)" if chosen else ""
        print(("[dry run] " if dry_run else "") + f"{snap.id} {data.get('name', '')!r}: {styles or '[] (too few visits)'}"
              + f", {len(points)} map points, " + (f"${daily:,.0f} a day" if daily is not None else "no costs") + note)
        if not dry_run:
            fields = {"derivedStyles": styles, "mapPoints": points}
            if daily is not None:
                fields["dailyCostUsd"] = daily
            snap.reference.update(fields)
        counts["converted"] += 1
    return counts


def project_id() -> str:
    """FIREBASE_PROJECT_ID, or the project_id inside the credentials file when that variable is empty."""
    settings = get_settings()
    if settings.firebase_project_id:
        return settings.firebase_project_id
    return json.loads(settings.credentials_path.read_text()).get("project_id") or "(unknown)"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--dry-run", action="store_true", help="print the changes without writing them")
    parser.add_argument("--all", action="store_true", help="also redo trips that already have derivedStyles")
    args = parser.parse_args()

    print(f"Project: {project_id()}" + ("  (dry run)" if args.dry_run else ""))
    counts = run(get_db(), get_recommender_config(), dry_run=args.dry_run, every_trip=args.all)
    print(", ".join(f"{k}={v}" for k, v in counts.items()))


if __name__ == "__main__":
    main()
